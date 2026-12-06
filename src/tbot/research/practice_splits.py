"""The fixed list of splits and the test of one split (DR-LEARN, 22 Nov 2026).

His words (Eastern time, Sun 22 Nov 2026, from the session transcript): 14:02:51 "what do you suggest on 6 it have to best and
optimized to decrease wrong trades yyou look at previous trades and chanegs adn do based on it. main goal it to make it better";
14:04:48 "yes, if no trades it have to look why no trades and try enhcing how and better we can do"; 14:07:58 "this rule applies to all
stargtegies"; 14:27:47 "advice on all" (the brief's eight questions answered with its advice: a split acts only with 5 or more
independent windows a side over 3 or more sessions, a one-sided t of 2.0, and a sign that holds with any one session removed).

**This module only counts. It reads values it is given and returns values.** It imports `tbot.research.eod_review` (the grids, the
step arithmetic, the allow list) and nothing else of the bot. It never reads the ledger, never writes a file and never names a setting
it may write: a :class:`SplitResult` carries a key, an old value and a new value that the CALLER (`rule_review.decide`) may turn into
a proposal after its own checks (room, failed steps, money, the operator's hand, the profit lock, a freeze).

**Why a fixed list.** Many ways to cut a small sample means one of them looks good by luck. So the list is written down before the
data is read (the brief of 22 Nov 2026, section 5.2); `tests/test_review_practice_splits.py` pins it; a split added or moved needs a
dated entry in CLAUDE.md. The first split of the fixed order that passes wins: the review does not pick the biggest gap of many.

**What a split is.** A *reading* a dial gates (the size of the move, an RSI, an ADX, a minute), a *zone* (the band of the reading
that the dial's next three steps would cut: the marginal trade, not the average one) and a *near-miss stream* (what the dial refuses
today, one to three steps beyond it). A tighter step is justified when the zone loses and does worse than the rest; a looser step
when the near-miss stream wins. A dial can only cut an edge, so a middle cell of a reading is never tested.

**What a window is.** One independent window: a hold of one hour with no overlap (`independent_obs`), never a raw row. Dollars
(a modelled one-hour option grade, before fees) and basis points (the underlying, direction-adjusted, before any option cost) are
never added; own and what-if windows are never added (the caller passes ONE basis). A value that is not a finite number is left out
and counted, never read as zero.

Not claimed: that a split that passes found an edge. The constants are set by a simulation of pure noise (brief, section 8.2: on pure
noise the rule steps the drive on about 3% of days, the desk on about 8.5% and `macd_rsi` on about 2.6%), not by the data. A step is a
hypothesis; the money verdict (`rule_review.judge_money`) judges it after five clean sessions.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tbot.market_calendar import ET, session_for
from tbot.research import eod_review as er

__all__ = [
    "DTE_BUCKETS",
    "GATES",
    "LONG_TERM_BREAK",
    "MIN_SIDE_SESSIONS",
    "MIN_SIDE_WINDOWS",
    "SPLITS",
    "SPLIT_IDS",
    "T_STAR",
    "UNDERLYING_COST_BP",
    "ZONE_STEPS",
    "LongTermResult",
    "LotInput",
    "Obs",
    "ReplayBar",
    "SideStats",
    "SplitInputs",
    "SplitResult",
    "SplitSpec",
    "TestOutcome",
    "evaluate_long_term",
    "evaluate_splits",
    "independent_obs",
    "loosen_test",
    "lot_windows",
    "occ_expiry",
    "one_sample_t",
    "paper_step",
    "render_results",
    "replay_exit",
    "replay_macd_bars",
    "side_stats",
    "splits_tested",
    "step_size",
    "stop_rule_hard",
    "tighten_test",
    "welch_t",
]

ZONE_STEPS = 3
"""The zone is the band that the dial's next ``ZONE_STEPS`` steps would cut (or add)."""

MIN_SIDE_WINDOWS = 5
"""Each side of a split needs at least this many independent windows (his advice, 14:27:47 ET)."""

MIN_SIDE_SESSIONS = 3
"""...on at least this many different sessions: a bad hour is not a pattern."""

T_STAR = 2.0
"""The one-sided t a gap must reach. Set by a simulation of noise (brief section 8.2): 1.0 steps a noisy desk on 35 to 42% of days."""

UNDERLYING_COST_BP = 18.0
"""A named hurdle for the underlying basis: about what a one-hour ticket costs (the 22 Nov report; its softer reading is 4 to 10 bp)."""

HOLD_MINUTES = 60.0
"""A window is a one-hour hold: the grade of a bar is the move to the bar 12 five-minute bars later."""

BAR_MINUTES = 5.0
GRADE_BARS = 12


# --------------------------------------------------------------------------------------------------------- one observation
@dataclass(frozen=True, slots=True)
class Obs:
    """One window of one stream. ``reading`` is what a dial gates (a fraction, an RSI, an ADX, a minute); ``value`` the grade
    (dollars or basis points, direction-adjusted, before fees); ``side`` ``"C"`` or ``"P"`` or ``""``."""

    day: dt.date
    at: dt.datetime
    reading: float | None
    value: float | None
    side: str = ""


def _finite(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def independent_obs(obs: Sequence[Obs], hold_minutes: float = HOLD_MINUTES) -> list[Obs]:
    """The non-overlapping subset: sorted by the END of each window (its start plus the hold), keep a window that starts at or after
    the end of the last one kept. Deterministic. The same sweep as `shadow.independent_rows`, on observations."""
    hold = dt.timedelta(minutes=hold_minutes)
    kept: list[Obs] = []
    last_end: dt.datetime | None = None
    for o in sorted(obs, key=lambda x: (x.at, x.day)):
        if last_end is None or o.at >= last_end:
            kept.append(o)
            last_end = o.at + hold
    return kept


# --------------------------------------------------------------------------------------------------------- statistics
def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def _var(values: Sequence[float]) -> float:
    m = _mean(values)
    return sum((v - m) ** 2 for v in values) / (len(values) - 1) if len(values) > 1 else 0.0


def welch_t(high: Sequence[float], low: Sequence[float]) -> float:
    """The one-sided Welch t of ``mean(high) - mean(low)``: positive when ``high`` is above ``low``. No spread at all is +inf, -inf
    or 0.0 by the sign of the gap (a t that is not a number would be read as a pass or a fail by accident)."""
    if len(high) < 2 or len(low) < 2:
        return 0.0
    gap = _mean(high) - _mean(low)
    se = math.sqrt(_var(high) / len(high) + _var(low) / len(low))
    if se == 0.0:
        return math.inf if gap > 0 else (-math.inf if gap < 0 else 0.0)
    return gap / se


def one_sample_t(values: Sequence[float], hurdle: float) -> float:
    """The t of ``mean(values) - hurdle`` over its own standard error."""
    if len(values) < 2:
        return 0.0
    gap = _mean(values) - hurdle
    se = math.sqrt(_var(values) / len(values))
    if se == 0.0:
        return math.inf if gap > 0 else (-math.inf if gap < 0 else 0.0)
    return gap / se


@dataclass(frozen=True, slots=True)
class SideStats:
    n: int = 0
    sessions: int = 0
    mean: float | None = None
    sd: float | None = None

    def text(self, unit: str) -> str:
        if self.n == 0 or self.mean is None:
            return "no window"
        sd = "" if self.sd is None else f", sd {self.sd:.1f}"
        return f"n={self.n} on {self.sessions} session(s), mean {self.mean:+.1f} {unit}{sd}"


def side_stats(obs: Sequence[Obs]) -> SideStats:
    vals = [o.value for o in obs if _finite(o.value)]
    if not vals:
        return SideStats()
    return SideStats(len(vals), len({o.day for o in obs if _finite(o.value)}), round(_mean(vals), 4),
                     round(math.sqrt(_var(vals)), 4) if len(vals) > 1 else None)


@dataclass(frozen=True, slots=True)
class TestOutcome:
    """The statistics of one side-by-side test, before the dial's own checks (room, reach)."""

    __test__ = False                          # not a pytest class, whatever its name starts with

    passed: bool
    failed: str | None
    zone: SideStats
    other: SideStats
    t: float | None = None
    left_out: int = 0
    note: str = ""


def _clean(obs: Sequence[Obs]) -> tuple[list[Obs], int]:
    kept = [o for o in obs if _finite(o.value)]
    return kept, len(obs) - len(kept)


def _need(stats: SideStats, label: str) -> str | None:
    if stats.n < MIN_SIDE_WINDOWS or stats.sessions < MIN_SIDE_SESSIONS:
        return (f"the {label} has {stats.n} window(s) on {stats.sessions} session(s): needs {MIN_SIDE_WINDOWS} on "
                f"{MIN_SIDE_SESSIONS}")
    return None


def _halves(days: Sequence[dt.date]) -> tuple[set[dt.date], set[dt.date]]:
    cut = len(days) // 2
    return set(days[:cut]), set(days[cut:])


def _vals(obs: Sequence[Obs]) -> list[float]:
    return [float(o.value) for o in obs if _finite(o.value)]


def _loso_tighten(z: Sequence[Obs], r: Sequence[Obs]) -> dt.date | None:
    """The first session whose removal breaks a tighten result (the zone no longer loses, or no longer does worse than the rest), else ``None``."""
    for day in sorted({o.day for o in (*z, *r)}):
        zz, rr_ = [_o for _o in z if _o.day != day], [_o for _o in r if _o.day != day]
        if not zz or not rr_ or not _mean(_vals(zz)) < 0 or not _mean(_vals(rr_)) > _mean(_vals(zz)):
            return day
    return None


def _loso_loosen(n_: Sequence[Obs], t_: Sequence[Obs], hurdle: float, compare: bool) -> tuple[dt.date, str] | None:
    """The first session whose removal breaks a loosen result, with the reason, else ``None``."""
    for day in sorted({o.day for o in n_}):
        rest = [o for o in n_ if o.day != day]
        if not rest or not _mean(_vals(rest)) > hurdle:
            return day, "the near-miss stream no longer beats the hurdle"
        if compare and not _mean(_vals(rest)) >= _mean(_vals(t_)):
            return day, "the near-miss stream is worse than the taken stream"
    return None


def _loso_stream(s: Sequence[Obs]) -> dt.date | None:
    """The first session whose removal makes the whole stream stop losing, else ``None``."""
    for day in sorted({o.day for o in s}):
        rest = [o for o in s if o.day != day]
        if not rest or not _mean(_vals(rest)) < 0:
            return day
    return None


def tighten_test(zone: Sequence[Obs], rest: Sequence[Obs], days: Sequence[dt.date]) -> TestOutcome:
    """Does the ZONE (the marginal windows a tighter dial would cut) lose, and do worse than the REST? Conditions, in order:
    each side has :data:`MIN_SIDE_WINDOWS` windows on :data:`MIN_SIDE_SESSIONS` sessions; the zone's mean is under zero; the rest's
    mean is above the zone's, by a one-sided Welch t of at least :data:`T_STAR`; with any one session removed the zone still loses
    and still does worse than the rest; the older and the newer half of ``days`` point the same way where both halves can be compared."""
    z, left_z = _clean(zone)
    r, left_r = _clean(rest)
    zs, rs = side_stats(z), side_stats(r)
    left = left_z + left_r

    def out(failed: str | None, t: float | None = None, note: str = "") -> TestOutcome:
        return TestOutcome(failed is None, failed, zs, rs, t, left, note)

    for stats, label in ((zs, "zone"), (rs, "rest")):
        missing = _need(stats, label)
        if missing:
            return out(missing)
    zv, rv = _vals(z), _vals(r)
    if not _mean(zv) < 0:
        return out(f"the zone's mean {_mean(zv):+.1f} is not under zero: a zone that does not lose is not cut")
    t = welch_t(rv, zv)
    if not _mean(rv) > _mean(zv) or not t >= T_STAR:
        return out(f"the rest's mean is above the zone's by t = {t:.2f}, under {T_STAR}", t)
    broken = _loso_tighten(z, r)
    if broken is not None:
        return out(f"leave-one-session-out: without {broken} the zone no longer loses or no longer does worse than the rest", t)
    for label, half in zip(("older", "newer"), _halves(days), strict=True):
        hz, hr = [o for o in z if o.day in half], [o for o in r if o.day in half]
        if hz and hr and not _mean(_vals(hr)) > _mean(_vals(hz)):
            return out(f"the {label} half of the look-back points the other way", t)
    return out(None, t)


def loosen_test(near: Sequence[Obs], taken: Sequence[Obs], days: Sequence[dt.date], *, hurdle: float) -> TestOutcome:
    """Would the NEAR-MISS stream (what the dial refuses today, a few steps beyond it) have won? Conditions, in order: the stream has
    :data:`MIN_SIDE_WINDOWS` windows on :data:`MIN_SIDE_SESSIONS` sessions; its mean is above ``hurdle`` (0 for dollars, the cost of a
    ticket for the underlying) by a one-sample t of at least :data:`T_STAR`; it is not worse than the taken stream's mean (compared only
    when the taken stream has the same minimum, else "too small to compare": `macd_rsi` trades about 0.3 a session, so a floor on the
    taken side would block every loosen for ever); with any one session removed the mean stays above the hurdle (and above the taken
    mean when compared); each half of ``days`` with a near-miss window has a mean above the hurdle."""
    n_, left = _clean(near)
    t_, _left_t = _clean(taken)
    ns, ts = side_stats(n_), side_stats(t_)

    def out(failed: str | None, t: float | None = None, note: str = "") -> TestOutcome:
        return TestOutcome(failed is None, failed, ns, ts, t, left, note)

    missing = _need(ns, "near-miss stream")
    if missing:
        return out(missing)
    nv = _vals(n_)
    t = one_sample_t(nv, hurdle)
    if not _mean(nv) > hurdle or not t >= T_STAR:
        return out(f"the near-miss mean {_mean(nv):+.1f} is not above the hurdle {hurdle:g} by t = {t:.2f} (needs {T_STAR})", t)
    compare = ts.n >= MIN_SIDE_WINDOWS
    note = "" if compare else f"the taken stream is too small to compare (n={ts.n}, needs {MIN_SIDE_WINDOWS}): the near-miss rule stands alone"
    if compare and not _mean(nv) >= _mean(_vals(t_)):
        return out(f"the near-miss mean {_mean(nv):+.1f} is worse than the taken stream's {_mean(_vals(t_)):+.1f}", t)
    broken_l = _loso_loosen(n_, t_, hurdle, compare)
    if broken_l is not None:
        return out(f"leave-one-session-out: without {broken_l[0]} {broken_l[1]}", t, note)
    for label, half in zip(("older", "newer"), _halves(days), strict=True):
        part = [o for o in n_ if o.day in half]
        if part and not _mean(_vals(part)) > hurdle:
            return out(f"the {label} half of the look-back does not beat the hurdle", t, note)
    return out(None, t, note)


def stream_test(stream: Sequence[Obs], days: Sequence[dt.date]) -> TestOutcome:
    """The whole stream tested against zero (S9: the cross floor shifts every strength, so no edge zone exists). It passes when the
    stream LOSES: n and sessions at the minimum, mean under zero by a one-sided t of at least :data:`T_STAR`, the sign holding with any
    one session removed and in each half that has a window."""
    s, left = _clean(stream)
    st = side_stats(s)

    def out(failed: str | None, t: float | None = None) -> TestOutcome:
        return TestOutcome(failed is None, failed, st, SideStats(), t, left, "the whole stream against zero: no zone exists")

    missing = _need(st, "stream")
    if missing:
        return out(missing)
    vals = _vals(s)
    t = -one_sample_t(vals, 0.0)
    if not _mean(vals) < 0 or not t >= T_STAR:
        return out(f"the stream's mean {_mean(vals):+.1f} is not under zero by t = {t:.2f} (needs {T_STAR})", t)
    broken_s = _loso_stream(s)
    if broken_s is not None:
        return out(f"leave-one-session-out: without {broken_s} the stream no longer loses", t)
    for label, half in zip(("older", "newer"), _halves(days), strict=True):
        part = [o for o in s if o.day in half]
        if part and not _mean(_vals(part)) < 0:
            return out(f"the {label} half of the look-back points the other way", t)
    return out(None, t)


# --------------------------------------------------------------------------------------------------------- the dials
def step_size(key: str, value: float) -> float:
    """The size of one step of ``key`` from ``value``: the grid step, but no more than a tenth of the value and no less than a tenth of
    the grid step (`eod_review.next_value`'s own arithmetic, without the clamp to the key's bounds: a zone is measured even at a grid end)."""
    _lo, _hi, step, _where = er.key_grid(key)
    return min(step, max(er.MAX_STEP_FRACTION * abs(value), er.MIN_STEP_OF_GRID * step))


GATES: dict[str, Callable[[float, float], bool]] = {
    "opening_drive_move_threshold": lambda reading, value: reading >= value,
    "macd_rsi_rsi_low": lambda reading, value: reading <= value,
    "macd_rsi_rsi_high": lambda reading, value: reading >= value,
    "macd_rsi_adx_flat": lambda reading, value: reading >= value,
    "macd_rsi_last_signal_min": lambda reading, value: reading <= value,
    "macd_rsi_cooloff_min": lambda reading, value: reading >= value,
    "signal_desk_mean_reversion_rsi_low": lambda reading, value: reading <= value,
    "signal_desk_mean_reversion_rsi_high": lambda reading, value: reading >= value,
}
"""``gate(reading, value)``: whether the dial at ``value`` lets ``reading`` through. Each line is the rule in the code that reads the
key (the cites are in `eod_review.LOOSER_SIGN`, pinned by `tests/test_eod_review_directions.py`)."""


@dataclass(frozen=True, slots=True)
class SplitSpec:
    sid: str
    strategy: str
    title: str
    reading: str
    basis: str
    """``dollars``, ``bp`` or ``long_term``."""
    tighter_key: str | None
    looser_key: str | None
    side: str = ""
    proposal_only: bool = False
    """S10 and S11 (`long_term`): a named proposal for his one-word yes, never a step."""


SPLITS: tuple[SplitSpec, ...] = (
    SplitSpec("S1", "opening_drive", "the drive's move from the open at the fire", "abs(move)", "dollars",
              "opening_drive_move_threshold", None),
    SplitSpec("S2", "macd_rsi", "MACD/RSI calls by the RSI at the signal bar", "RSI", "bp", "macd_rsi_rsi_low", "macd_rsi_rsi_low", "C"),
    SplitSpec("S3", "macd_rsi", "MACD/RSI puts by the RSI at the signal bar", "RSI", "bp", "macd_rsi_rsi_high", "macd_rsi_rsi_high", "P"),
    SplitSpec("S4", "macd_rsi", "MACD/RSI by the ADX at the signal bar", "ADX", "bp", "macd_rsi_adx_flat", "macd_rsi_adx_flat"),
    SplitSpec("S5", "macd_rsi", "MACD/RSI by the minute after the open", "minutes after the open", "bp", "macd_rsi_last_signal_min", None),
    SplitSpec("S6", "macd_rsi", "MACD/RSI by the minutes since the last signal", "minutes since the last signal", "bp",
              "macd_rsi_cooloff_min", None),
    SplitSpec("S7", "signal_desk", "desk mean-reversion calls by the chart RSI", "chart RSI", "dollars",
              "signal_desk_mean_reversion_rsi_low", "signal_desk_mean_reversion_rsi_low", "C"),
    SplitSpec("S8", "signal_desk", "desk mean-reversion puts by the chart RSI", "chart RSI", "dollars",
              "signal_desk_mean_reversion_rsi_high", "signal_desk_mean_reversion_rsi_high", "P"),
    SplitSpec("S9", "signal_desk", "the desk's plain macd_cross what-if stream as a whole", "the stream", "dollars",
              "signal_desk_macd_cross_floor", None),
    SplitSpec("S10", "long_term", "long_term lots by their path against the stop line (a replay)", "lowest bid against the stop",
              "long_term", "long_term_stop_fraction", "long_term_stop_fraction", proposal_only=True),
    SplitSpec("S11", "long_term", "long_term lots by the DTE bucket farthest from the target", "days to expiry", "long_term",
              "long_term_target_dte", "long_term_target_dte", proposal_only=True),
)
"""The fixed list (brief of 22 Nov 2026, section 5.2). Pinned by `tests/test_review_practice_splits.py`. Not in the list, on purpose:
the drive's side (no dial; the 22 Nov report found it flips between samples), its time of day (`opening_drive_first_entry_min` is not on
the allow-list: a step is at most 10% of the value), its ADX (no dial), spread and cost (the cost gate is on the deny list). Those are
in the trade cards and in "needs code, or your word", never a step."""

SPLIT_IDS = tuple(s.sid for s in SPLITS)


# --------------------------------------------------------------------------------------------------------- the MACD replay
@dataclass(frozen=True, slots=True)
class ReplayBar:
    """One stored five-minute reading of `macd_rsi_bar`, with the rule re-applied at the dials it was given."""

    day: dt.date
    bar_ts: dt.datetime
    closes_at: dt.datetime
    rsi: float | None
    hist: float | None
    hist_prev: float | None
    hist_prev2: float | None
    adx: float | None
    close: float | None
    call_shape: bool
    put_shape: bool
    status: str
    """``signal``, ``flat-ignored``, ``no-signal`` at the replay's dials, or ``unknown`` (a reading, its predecessor's
    ``hist_prev``, or a number is missing: unknown is not a signal and not a refusal)."""
    side: str | None
    up_bp: float | None
    """The move of ``close`` to the close of the bar one hour later in the same table (up positive), in basis points; ``None``
    when that bar is not there."""


def _aware(raw: object) -> dt.datetime | None:
    if isinstance(raw, dt.datetime):
        return raw if raw.tzinfo is not None else None
    return er._aware(raw)


def _day_of(raw: object, fallback: dt.datetime) -> dt.date:
    if isinstance(raw, dt.date) and not isinstance(raw, dt.datetime):
        return raw
    try:
        return dt.date.fromisoformat(str(raw))
    except ValueError:
        return fallback.astimezone(ET).date()


def replay_macd_bars(bars: Sequence[Mapping[str, Any]], *, rsi_low: float, rsi_high: float, adx_flat: float) -> list[ReplayBar]:
    """Re-apply the strategy's own rule to stored readings at the dials given (`shadow_learning/compute/macd_rsi.py`,
    ``evaluate_bars``: a call is RSI <= low, the histogram under zero and just turned up (``hist > hist_prev`` and ``hist_prev <=
    hist_prev2``); a put the mirror; an ADX under the flat line makes it ``flat-ignored``). The table stores ``hist`` and ``hist_prev``;
    ``hist_prev2`` is the ``hist_prev`` of the bar five minutes earlier in the same table. A guard test runs the REAL rule over a tape,
    takes the rows it would store and compares the replay's status with the stored one: a later change to the rule fails it.

    Pure. The window of the signal (09:35 to 15:00) is not applied: the table holds only in-window bars."""
    five = dt.timedelta(minutes=BAR_MINUTES)
    rows: list[tuple[dt.date, dt.datetime, Mapping[str, Any]]] = []
    for bar in bars:
        ts = _aware(bar.get("bar_ts"))
        if ts is None:
            continue
        rows.append((_day_of(bar.get("day"), ts), ts, bar))
    rows.sort(key=lambda r: (r[0], r[1]))
    by_ts = {(d, ts): bar for d, ts, bar in rows}
    out: list[ReplayBar] = []
    for day, ts, bar in rows:
        closes = _aware(bar.get("closes_at")) or ts + five
        nums = {k: bar.get(k) for k in ("rsi", "hist", "hist_prev", "adx", "close")}
        prev = by_ts.get((day, ts - five))
        prev2 = prev.get("hist_prev") if prev is not None else None
        later = by_ts.get((day, ts + dt.timedelta(minutes=HOLD_MINUTES)))
        close_later = later.get("close") if later is not None else None
        up_bp = None
        if _finite(nums["close"]) and _finite(close_later) and float(nums["close"]) > 0:
            up_bp = (float(close_later) / float(nums["close"]) - 1.0) * 1e4
        if not all(_finite(v) for v in nums.values()) or not _finite(prev2):
            out.append(ReplayBar(day, ts, closes, None, None, None, None, None, None, False, False, "unknown", None, up_bp))
            continue
        rsi, hist, hist_prev, adx = (float(nums[k]) for k in ("rsi", "hist", "hist_prev", "adx"))
        hist_prev2 = float(prev2)
        call_shape = hist < 0.0 and hist > hist_prev and hist_prev <= hist_prev2
        put_shape = hist > 0.0 and hist < hist_prev and hist_prev >= hist_prev2
        call = rsi <= rsi_low and call_shape
        put = rsi >= rsi_high and put_shape
        if call or put:
            status = "flat-ignored" if adx < adx_flat else "signal"
            side: str | None = "call" if call else "put"
        else:
            status, side = "no-signal", None
        out.append(ReplayBar(day, ts, closes, rsi, hist, hist_prev, hist_prev2, adx, float(nums["close"]), call_shape, put_shape,
                             status, side, up_bp))
    return out


# --------------------------------------------------------------------------------------------------------- the inputs
@dataclass(frozen=True, slots=True)
class SplitInputs:
    """What the splits read, built by the caller from the ledger (the script) or by hand (a test). Dollar streams are the MONEY
    sample's independent windows of ONE basis (`rule_review.split_windows`); the MACD readings are the stored `macd_rsi_bar` rows of the
    look-back (`eod_review.load_macd_readings`)."""

    days: tuple[dt.date, ...]
    """The CLEAN sessions of the look-back, oldest first (degraded sessions are not in it)."""
    drive: Sequence[Obs] = ()
    """S1: the drive's windows; ``reading`` is the absolute move from the open at the fire."""
    macd_bars: Sequence[Mapping[str, Any]] = ()
    desk_rsi: Sequence[Obs] = ()
    """S7 and S8: the desk's plain mean-reversion windows; ``reading`` is the chart RSI at the view, ``side`` ``C`` or ``P``."""
    desk_cross: Sequence[Obs] = ()
    """S9: the desk's plain ``macd_cross`` windows."""


# --------------------------------------------------------------------------------------------------------- one split's result
@dataclass(frozen=True, slots=True)
class SplitResult:
    sid: str
    strategy: str
    direction: str
    key: str | None
    basis: str
    passed: bool
    failed: str | None
    zone: SideStats
    other: SideStats
    t: float | None = None
    reach: int | None = None
    old: float | int | None = None
    new: float | int | None = None
    no_room: bool = False
    widen_for_word: bool = False
    note: str = ""
    left_out: int = 0
    stats_passed: bool = False
    """The statistics passed (before room and reach): a dial at a grid end can still show evidence for a wider limit."""
    window_note: str = ""

    @property
    def unit(self) -> str:
        return "bp" if self.basis == "bp" else "$"

    def evidence(self) -> dict[str, Any]:
        return {"label": "I", "split": self.sid, "direction": self.direction, "basis": self.basis,
                "zone": _stats_json(self.zone), "other": _stats_json(self.other), "t": _num(self.t), "reach": self.reach,
                "t_star": T_STAR, "min_side_windows": MIN_SIDE_WINDOWS, "min_side_sessions": MIN_SIDE_SESSIONS,
                "zone_steps": ZONE_STEPS, "fees": "before fees", "note": self.note}

    def line(self) -> str:
        side = "zone" if self.direction == "tighter" else "near-miss"
        other = "rest" if self.direction == "tighter" else "taken"
        move = "" if self.key is None else (f" `{self.key}` {self.old} -> {self.new}" if self.new is not None
                                           else f" `{self.key}` {self.old} (no room)")
        verdict = "PASS" if self.passed else f"no: {self.failed}"
        t = "" if self.t is None else f", t {self.t:.2f}"
        reach = "" if self.reach is None else f", reach {self.reach}"
        return (f"{self.sid} {self.direction}{move}: {side} {self.zone.text(self.unit)}; {other} {self.other.text(self.unit)}{t}{reach}"
                f" -> {verdict}" + (f" ({self.note})" if self.note else ""))


def _num(value: float | None) -> float | None:
    return None if value is None or not math.isfinite(value) else round(value, 4)


def _stats_json(s: SideStats) -> dict[str, Any]:
    return {"n": s.n, "sessions": s.sessions, "mean": s.mean, "sd": s.sd}


def splits_tested(results: Sequence[SplitResult]) -> int:
    """K: how many splits were tested (a reader sees the number of tries)."""
    return len({r.sid for r in results})


def render_results(strategy: str, results: Sequence[SplitResult]) -> str:
    """The day file's block: K, then one line per split and direction with n, sessions, means, t, reach and the first failed condition."""
    head = (f"K = {splits_tested(results)} split(s) tested for `{strategy}` today (fixed list, fixed order, first pass wins; a step "
            f"needs {MIN_SIDE_WINDOWS} windows on {MIN_SIDE_SESSIONS} sessions a side, t >= {T_STAR}, the sign held with any one "
            "session removed; before fees)")
    return "\n".join([head, *(f"- {r.line()}" for r in results)])


# --------------------------------------------------------------------------------------------------------- evaluating splits
def _value(settings: Mapping[str, Any], key: str) -> float | None:
    v = settings.get(key)
    return float(v) if _finite(v) else None


def _result(spec: SplitSpec, direction: str, key: str | None, outcome: TestOutcome, *, old: float | None, reach: int | None,
            new: float | int | None, basis: str, extra: str = "") -> SplitResult:
    failed = outcome.failed
    no_room = False
    widen = False
    if key is not None and old is not None and new is None:
        no_room = True
        widen = outcome.passed and direction == "looser"
        failed = failed or "no room: the dial is at the end of its grid (the review never widens a limit)"
    if failed is None and (reach is None or reach < 1):
        failed = f"reach {reach}: the one-step move would change no recorded window or bar"
    passed = failed is None
    note = "; ".join(x for x in (outcome.note, extra) if x)
    return SplitResult(spec.sid, spec.strategy, direction, key, basis, passed, failed, outcome.zone, outcome.other, outcome.t, reach,
                       old, new, no_room, widen, note, outcome.left_out, stats_passed=outcome.passed)


def _no_stream(spec: SplitSpec, direction: str, why: str) -> SplitResult:
    return SplitResult(spec.sid, spec.strategy, direction, spec.looser_key if direction == "looser" else spec.tighter_key, spec.basis,
                       False, why, SideStats(), SideStats())


def _classify(key: str, value: float, pool: Sequence[Obs]) -> tuple[list[Obs], list[Obs], list[Obs], list[Obs]]:
    """``(zone, rest, near, taken)``: ``taken`` pass the dial at ``value``; ``zone`` are the taken ones the next ``ZONE_STEPS`` TIGHTER
    steps would cut; ``rest`` the other taken; ``near`` the refused ones the next ``ZONE_STEPS`` LOOSER steps would let through."""
    gate = GATES[key]
    width = ZONE_STEPS * step_size(key, value)
    sign = er.LOOSER_SIGN[key]
    tight_at = value - sign * width
    loose_at = value + sign * width
    taken = [o for o in pool if o.reading is not None and gate(o.reading, value)]
    zone = [o for o in taken if not gate(o.reading, tight_at)]           # type: ignore[arg-type]
    rest = [o for o in taken if gate(o.reading, tight_at)]               # type: ignore[arg-type]
    near = [o for o in pool if o.reading is not None and not gate(o.reading, value) and gate(o.reading, loose_at)]
    return zone, rest, near, taken


def _reach_tighter(key: str, value: float, new: float, zone: Sequence[Obs]) -> int:
    gate = GATES[key]
    return sum(1 for o in zone if o.reading is not None and not gate(o.reading, new))


def _reach_looser(key: str, new: float, near: Sequence[Obs]) -> int:
    gate = GATES[key]
    return sum(1 for o in near if o.reading is not None and gate(o.reading, new))


def _tighter_and_looser(spec: SplitSpec, settings: Mapping[str, Any], days: Sequence[dt.date], pool: Sequence[Obs], *,
                        sweep: bool, extra_near: Sequence[Obs] = (), near_hurdle: float = 0.0,
                        near_basis: str | None = None, near_note: str = "") -> list[SplitResult]:
    """Both directions of one split, from a pool of candidate observations (every window that meets every OTHER condition of the rule),
    classified by the dial's own gate. ``extra_near`` is a near-miss stream recorded apart (the desk's RSI proxy)."""
    out: list[SplitResult] = []
    key_t, key_l = spec.tighter_key, spec.looser_key
    gate_key = key_t or key_l
    assert gate_key is not None
    value = _value(settings, gate_key)
    if value is None:
        why = f"the value of `{gate_key}` the bot runs on could not be read"
        return [_no_stream(spec, "tighter", why), *([_no_stream(spec, "looser", why)] if key_l else [])]
    zone, rest, near, taken = _classify(gate_key, value, pool)
    if sweep:
        zone, rest, near, taken = (independent_obs(x) for x in (zone, rest, near, taken))
    # ---- tighter
    if key_t is None:
        out.append(_no_stream(spec, "tighter", "no tighter dial for this split"))
    else:
        outcome = tighten_test(zone, rest, days)
        new = er.next_value(key_t, value, "tighter")
        reach = None if new is None else _reach_tighter(key_t, value, float(new), zone)
        out.append(_result(spec, "tighter", key_t, outcome, old=value, reach=reach, new=new, basis=spec.basis))
    # ---- looser
    if key_l is None:
        out.append(_no_stream(spec, "looser", "no near-miss stream is recorded for this split (the looser side of rule 4 reads the "
                                              "day's refusals instead)"))
    else:
        dollar_near = independent_obs(near) if sweep else list(near)
        ds = side_stats(dollar_near)
        if not extra_near or (ds.n >= MIN_SIDE_WINDOWS and ds.sessions >= MIN_SIDE_SESSIONS):
            # the windows the dial refuses NOW (recorded under an older, looser dial) are a RECORDED near-miss stream: preferred
            near_all, hurdle, compare, basis_l, note_l = (dollar_near, UNDERLYING_COST_BP if spec.basis == "bp" else 0.0, taken, spec.basis, "")
        else:
            # else the stream recorded apart (the desk's RSI proxy, basis points). Dollars and basis points are never added: one or the other
            loose_at = value + er.LOOSER_SIGN[key_l] * ZONE_STEPS * step_size(key_l, value)
            near_all = independent_obs([o for o in extra_near if o.reading is not None and not GATES[key_l](o.reading, value)
                                        and GATES[key_l](o.reading, loose_at)])
            hurdle, compare, basis_l, note_l = near_hurdle, [], near_basis or spec.basis, near_note
        outcome = loosen_test(near_all, compare, days, hurdle=hurdle)
        new_l = er.next_value(key_l, value, "looser")
        reach_l = None if new_l is None else _reach_looser(key_l, float(new_l), near_all)
        out.append(_result(spec, "looser", key_l, outcome, old=value, reach=reach_l, new=new_l, basis=basis_l, extra=note_l))
    return out


def _macd_pool(bars: Sequence[ReplayBar], *, spec_id: str, settings: Mapping[str, Any]) -> list[Obs]:
    low, high, flat = (float(settings[k]) for k in ("macd_rsi_rsi_low", "macd_rsi_rsi_high", "macd_rsi_adx_flat"))
    out: list[Obs] = []
    prev_signal: dict[dt.date, dt.datetime] = {}
    session_open: dict[dt.date, dt.datetime] = {}
    for b in bars:
        if b.status == "unknown" or b.up_bp is None or b.adx is None or b.rsi is None:
            if b.status == "signal":
                prev_signal[b.day] = b.closes_at
            continue
        if spec_id == "S2" and b.call_shape and b.adx >= flat:
            out.append(Obs(b.day, b.closes_at, b.rsi, b.up_bp, "C"))
        elif spec_id == "S3" and b.put_shape and b.adx >= flat:
            out.append(Obs(b.day, b.closes_at, b.rsi, -b.up_bp, "P"))
        elif spec_id == "S4":
            if b.call_shape and b.rsi <= low:
                out.append(Obs(b.day, b.closes_at, b.adx, b.up_bp, "C"))
            elif b.put_shape and b.rsi >= high:
                out.append(Obs(b.day, b.closes_at, b.adx, -b.up_bp, "P"))
        elif spec_id in ("S5", "S6") and b.status == "signal":
            sign = 1.0 if b.side == "call" else -1.0
            if spec_id == "S5":
                if b.day not in session_open:
                    sess = session_for(b.day)
                    if sess is None:
                        continue
                    session_open[b.day] = sess.open
                minutes = (b.closes_at - session_open[b.day]).total_seconds() / 60.0
                out.append(Obs(b.day, b.closes_at, minutes, sign * b.up_bp, "C" if sign > 0 else "P"))
            else:
                last = prev_signal.get(b.day)
                since = math.inf if last is None else (b.closes_at - last).total_seconds() / 60.0
                out.append(Obs(b.day, b.closes_at, since, sign * b.up_bp, "C" if sign > 0 else "P"))
        if b.status == "signal":
            prev_signal[b.day] = b.closes_at
    return out


def _rsi_proxy(bars: Sequence[ReplayBar], side: str) -> list[Obs]:
    """The desk's near-miss reading from the MACD/RSI bar record (brief, G-S1): ``rsi`` equals the desk's chart RSI within 1.0 on 98%
    of 553 cycles. Every readable bar, graded on the underlying one hour later (a call is the move up, a put the move down)."""
    out: list[Obs] = []
    for b in bars:
        if b.rsi is None or b.up_bp is None:
            continue
        out.append(Obs(b.day, b.closes_at, b.rsi, b.up_bp if side == "C" else -b.up_bp, side))
    return out


def evaluate_splits(strategy: str, inputs: SplitInputs, settings: Mapping[str, Any]) -> list[SplitResult]:
    """The results of every non-proposal split of ``strategy`` in the fixed order (S1 to S9), each as a tighter and a looser result.
    A strategy with no split returns ``[]``. ``long_term`` is not here: its splits are proposals (`long_term_results`)."""
    days = tuple(inputs.days)
    results: list[SplitResult] = []
    replay: list[ReplayBar] | None = None
    if strategy == "macd_rsi":
        needed = ("macd_rsi_rsi_low", "macd_rsi_rsi_high", "macd_rsi_adx_flat")
        if all(_value(settings, k) is not None for k in needed):
            replay = replay_macd_bars(inputs.macd_bars, rsi_low=float(settings["macd_rsi_rsi_low"]),
                                      rsi_high=float(settings["macd_rsi_rsi_high"]), adx_flat=float(settings["macd_rsi_adx_flat"]))
    for spec in SPLITS:
        if spec.strategy != strategy or spec.proposal_only:
            continue
        if spec.sid == "S1":
            results.extend(_tighter_and_looser(spec, settings, days, inputs.drive, sweep=False))
        elif spec.sid in ("S2", "S3", "S4", "S5", "S6"):
            if replay is None:
                why = "a MACD/RSI dial or the stored readings could not be read"
                results.extend([_no_stream(spec, "tighter", why), *([_no_stream(spec, "looser", why)] if spec.looser_key else [])])
            else:
                pool = _macd_pool(replay, spec_id=spec.sid, settings=settings)
                results.extend(_tighter_and_looser(spec, settings, days, pool, sweep=True))
        elif spec.sid in ("S7", "S8"):
            side = spec.side
            windows = [o for o in inputs.desk_rsi if o.side == side]
            desk_replay = replay_macd_bars(inputs.macd_bars, rsi_low=0.0, rsi_high=100.0, adx_flat=0.0) if inputs.macd_bars else []
            proxy = _rsi_proxy(desk_replay, side)
            results.extend(_tighter_and_looser(
                spec, settings, days, windows, sweep=False, extra_near=proxy, near_hurdle=UNDERLYING_COST_BP, near_basis="bp",
                near_note="the near-miss stream is the MACD/RSI bar record's RSI, graded on the underlying (a proxy, never added to dollars)"))
        elif spec.sid == "S9":
            outcome = stream_test(inputs.desk_cross, days)
            key = spec.tighter_key
            value = _value(settings, key) if key else None
            if key is None or value is None:
                results.append(_no_stream(spec, "tighter", f"the value of `{key}` could not be read"))
            else:
                new = er.next_value(key, value, "tighter")
                reach = len([o for o in inputs.desk_cross if _finite(o.value)]) if new is not None else None
                results.append(_result(spec, "tighter", key, outcome, old=value, reach=reach, new=new, basis=spec.basis,
                                       extra="reach is the stream's size: the floor shifts every cross's strength (an upper bound)"))
            results.append(_no_stream(spec, "looser", "no near-miss stream is recorded for this split"))
    return results


__all__ += ["stream_test"]


# --------------------------------------------------------------------------------------------------------- long_term (S10, S11)
LONG_TERM_BREAK = dt.date(2026, 11, 19)
"""The break of the `long_term` series: from 19 Nov 2026 a lot is sold the day it is bought (LONG-TERM-SAME-DAY) and R7 is off for its buys
(PAPER-LOSS-HALTS-OFF). A lot opened earlier was held overnight and is a different strategy: never pooled with the same-day lots."""

DTE_BUCKETS: tuple[tuple[str, int, int, float], ...] = (
    ("21 days or fewer", 0, 21, 14.0), ("22 to 35 days", 22, 35, 28.0), ("36 days or more", 36, 10_000, 45.0))
"""``(label, low, high, representative days)``: S11 tests the bucket FARTHEST from `long_term_target_dte`."""


@dataclass(frozen=True, slots=True)
class LotInput:
    """One closed paper lot of `long_term`, with its own recorded bids while held. Built by the script from the round trips and
    `eod_review.load_lot_paths`; never read from the ledger here."""

    day: dt.date
    occ: str
    opened_at: dt.datetime
    closed_at: dt.datetime
    entry: float
    exit: float
    quantity: int
    net: float | None
    """Dollars after fees (the ledger's)."""
    bids: tuple[tuple[dt.datetime, float | None, float | None], ...] = ()
    """``(cycle_at, bid, quote_age_s)``: the lot's own path. Only a FRESH printed bid (age 0 to 30 s) is ever acted on in a replay."""


def occ_expiry(occ: str) -> dt.date | None:
    """The expiry in an OCC symbol (``TSLA261204C00400000`` is 2026-12-04), or ``None`` when it cannot be read."""
    import re

    m = re.search(r"(\d{2})(\d{2})(\d{2})[CP]\d{8}$", occ)
    if m is None:
        return None
    try:
        return dt.date(2000 + int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


EDGE_TOLERANCE = 1e-9
"""The exits' own tolerance at an exact edge (`long_term_exits.EDGE_TOLERANCE`, W2-MONEY M-1): a bid at exactly +15% sells."""


def stop_rule_hard(settings: Mapping[str, Any], stop: float) -> float | None:
    """The hard line of the stop's second reading as the BOT reads it from ``settings`` (LONG-TERM-STOP-2READINGS, 27 Nov 2026), or ``None``
    when the rule is off: the switch is not exactly ``True``, the hard line is not a number from 0.10 to 0.50, or it is not above ``stop``
    (the live reader, ``long_term.stop_second_reading_from_config``, switches itself off then). The review models the live rule in both
    arms of S10 from this."""
    if settings.get("long_term_stop_second_reading") is not True:
        return None
    hard = settings.get("long_term_stop_hard_fraction")
    if not _finite(hard) or isinstance(hard, bool) or not 0.10 <= float(hard) <= 0.50 or not float(hard) > stop:
        return None
    return float(hard)


def replay_exit(lot: LotInput, stop: float, target: float | None, hard: float | None = None
                ) -> tuple[float, str, dt.datetime | None]:
    """``(exit price, reason, time)`` the `long_term` rules would have given on the lot's recorded FRESH bids with this ``stop`` and
    ``target``: the first fresh printed bid at or past +target sells (``target``), at or past -stop sells (``stop``); a lot that never
    reached either keeps the exit it really had (``actual``). **Hindsight on a sample of bids, one a cycle: not a fill model.** A bid
    between two cycles is invisible; a stale, unstamped or missing bid is never used. **It models the target and the stop only, not the
    profit floor** (LONG-TERM-PROFIT-FLOOR, 24 Nov 2026: an armed lot sold when a fresh printed bid falls back to its floor level, a share of its price paid), so a proposal read from it is
    "without the profit floor"; nothing applies it. With ``hard`` (LONG-TERM-STOP-2READINGS, 27 Nov 2026: :func:`stop_rule_hard`) the stop
    is the live rule: a bid at or under the line sells only when the PREVIOUS fresh bid was at or under it too, or at once at ``hard`` below
    the price paid; a stale bid neither counts nor resets, as the engine's memory does."""
    previous: float | None = None
    for at, bid, age in sorted(lot.bids, key=lambda b: b[0]):
        if bid is None or age is None or not 0.0 <= age <= er.FRESH_QUOTE_AGE_S or lot.entry <= 0:
            continue
        change = (bid - lot.entry) / lot.entry
        if target is not None and change >= target - EDGE_TOLERANCE:
            return float(bid), "target", at
        if change <= -stop + EDGE_TOLERANCE:
            if hard is None or change <= -hard + EDGE_TOLERANCE:
                return float(bid), "stop", at
            if previous is not None and (previous - lot.entry) / lot.entry <= -stop + EDGE_TOLERANCE:
                return float(bid), "stop", at
        previous = float(bid)
    return lot.exit, "actual", None


@dataclass(frozen=True, slots=True)
class LongTermResult:
    """The result of S10 or S11 for ONE candidate move of ONE key. A PROPOSAL: the caller turns a pass into a named line for his
    one-word yes, never a ledger row and never a write."""

    sid: str
    key: str
    move: str
    """``tighter`` or ``looser`` (the stop), ``shorter`` or ``longer`` (the target expiry)."""
    old: float | int
    new: float | int | None
    passed: bool
    failed: str | None
    n: int
    sessions: int
    mean: float | None
    t: float | None
    net_now: float | None = None
    net_with: float | None = None
    changed: int = 0
    worst: str = ""
    note: str = ""

    def line(self) -> str:
        head = f"{self.sid} `{self.key}` {self.old} -> {self.new} ({self.move})"
        if self.passed:
            return f"{head}: PASS, {self.changed} lot(s) change, mean {self.mean:+.2f} $ a changed lot, t {self.t:.2f}"
        return f"{head}: no: {self.failed}"


def lot_windows(lots: Sequence[LotInput]) -> list[LotInput]:
    """Independent lots: sorted by close, keep a lot that opened at or after the close of the last one kept (RD20-1: eight lots held
    together are not eight trades)."""
    kept: list[LotInput] = []
    for lot in sorted(lots, key=lambda x: (x.closed_at, x.opened_at)):
        if not kept or lot.opened_at >= kept[-1].closed_at:
            kept.append(lot)
    return kept


def _paired(diffs: Sequence[tuple[dt.date, float]], days: Sequence[dt.date]) -> tuple[str | None, float | None, float | None]:
    """The paired test of S10: ``(failed, mean, t)`` for the per-lot differences ``candidate - current`` of the lots that CHANGE."""
    vals = [d for _day, d in diffs]
    sessions = len({day for day, _d in diffs})
    if len(vals) < MIN_SIDE_WINDOWS or sessions < MIN_SIDE_SESSIONS:
        return (f"{len(vals)} lot(s) change on {sessions} session(s): needs {MIN_SIDE_WINDOWS} on {MIN_SIDE_SESSIONS}", None, None)
    mean = _mean(vals)
    t = one_sample_t(vals, 0.0)
    if not mean > 0 or not t >= T_STAR:
        return (f"the change's mean {mean:+.2f} $ a lot is not above zero by t = {t:.2f} (needs {T_STAR})", mean, t)
    for day in sorted({d for d, _v in diffs}):
        rest = [v for d, v in diffs if d != day]
        if not rest or not _mean(rest) > 0:
            return (f"leave-one-session-out: without {day} the change no longer helps", mean, t)
    for label, half in zip(("older", "newer"), _halves(days), strict=True):
        part = [v for d, v in diffs if d in half]
        if part and not _mean(part) > 0:
            return (f"the {label} half of the look-back points the other way", mean, t)
    return None, mean, t


def paper_step(key: str, current: float, move: str) -> float | int | None:
    """One step of a `long_term` proposal key: `eod_review.next_value`'s arithmetic (the grid step, at most a tenth of the value) for the two
    keys this review may PROPOSE, through a copy so that the denied path of `next_value` stays closed. ``None`` at a grid end."""
    if key not in ("long_term_stop_fraction", "long_term_target_dte"):
        raise ValueError(f"{key!r} is not a key this review may propose a value for")
    lo, hi, step, _where = er.key_grid(key)
    used = min(step, max(er.MAX_STEP_FRACTION * abs(current), er.MIN_STEP_OF_GRID * step))
    sign = {"tighter": -1, "looser": +1, "shorter": -1, "longer": +1}[move]
    raw = min(hi, max(lo, current + sign * used))
    value: float | int = round(raw) if key == "long_term_target_dte" else round(raw, min(10, max(0, 3 - math.floor(math.log10(used)))))
    return value if (value - current) * sign > 0 else None


def evaluate_long_term(lots: Sequence[LotInput], settings: Mapping[str, Any], days: Sequence[dt.date]) -> list[LongTermResult]:
    """S10 and S11 over the lots of the same-day regime (`LONG_TERM_BREAK` on). **S10:** replay each lot's recorded fresh bids at the stop
    now, one step tighter and one step looser (the take-profit is held by the operator and is not moved: row 46); the lots whose
    result CHANGES are tested as a paired difference. **S11:** the DTE bucket farthest from the target expiry, tested as a zone against the
    rest on the lots' net after fees. Both are hindsight on a sample of bids: not a fill model, not a finding."""
    out: list[LongTermResult] = []
    stop, target = _value(settings, "long_term_stop_fraction"), _value(settings, "long_term_take_profit_fraction")
    kept = lot_windows([lot for lot in lots if lot.opened_at.astimezone(ET).date() >= LONG_TERM_BREAK])
    if stop is not None and target is not None:
        for move in ("tighter", "looser"):
            new = paper_step("long_term_stop_fraction", stop, move)
            if new is None:
                out.append(LongTermResult("S10", "long_term_stop_fraction", move, stop, None, False,
                                          "no room: the dial is at the end of its grid", 0, 0, None, None))
                continue
            diffs: list[tuple[dt.date, float]] = []
            net_now = net_with = 0.0
            worst: tuple[float, LotInput, dt.datetime | None] | None = None
            for lot in kept:
                now_px, _r, _t = replay_exit(lot, stop, target, hard=stop_rule_hard(settings, stop))
                new_px, reason, at = replay_exit(lot, float(new), target, hard=stop_rule_hard(settings, float(new)))
                d = (new_px - now_px) * 100.0 * lot.quantity
                net_now += (now_px - lot.entry) * 100.0 * lot.quantity
                net_with += (new_px - lot.entry) * 100.0 * lot.quantity
                if abs(d) > 1e-9:
                    diffs.append((lot.day, d))
                    if worst is None or d < worst[0]:
                        worst = (d, lot, at if reason == "stop" else None)
            failed, mean, t = _paired(diffs, days)
            text = ""
            if worst is not None and worst[0] < 0 and worst[2] is not None:
                level = worst[1].entry * (1.0 + target)
                later = any(b is not None and b >= level and at_ > worst[2] and a is not None and 0 <= a <= er.FRESH_QUOTE_AGE_S
                            for at_, b, a in worst[1].bids)
                text = (f"{worst[1].occ} would have been stopped at {worst[2].astimezone(ET):%H:%M} ET (${worst[0]:+.2f})"
                        + (" and later reached the target" if later else ""))
            out.append(LongTermResult("S10", "long_term_stop_fraction", move, stop, new, failed is None, failed, len(diffs),
                                      len({d for d, _v in diffs}), mean, t, round(net_now, 2), round(net_with, 2), len(diffs), text,
                                      "hindsight on a sample of recorded fresh bids; fees not modelled (the same fees are assumed)"))
    else:
        out.append(LongTermResult("S10", "long_term_stop_fraction", "tighter", stop or 0, None, False,
                                  "the stop or the take-profit the bot runs on could not be read", 0, 0, None, None))
    target_dte = _value(settings, "long_term_target_dte")
    if target_dte is None:
        out.append(LongTermResult("S11", "long_term_target_dte", "shorter", 0, None, False,
                                  "the target expiry the bot runs on could not be read", 0, 0, None, None))
        return out
    far = max(DTE_BUCKETS, key=lambda b: abs(b[3] - target_dte))
    zone: list[Obs] = []
    rest: list[Obs] = []
    for lot in kept:
        expiry = occ_expiry(lot.occ)
        if expiry is None or lot.net is None:
            continue
        dte = (expiry - lot.opened_at.astimezone(ET).date()).days
        bucket = next((b for b in DTE_BUCKETS if b[1] <= dte <= b[2]), None)
        (zone if bucket is far else rest).append(Obs(lot.day, lot.closed_at, float(dte), lot.net))
    outcome = tighten_test(zone, rest, days)
    move = "shorter" if far[3] > target_dte else "longer"
    new_dte = paper_step("long_term_target_dte", target_dte, move)
    failed = outcome.failed or (None if new_dte is not None else "no room: the dial is at the end of its grid")
    out.append(LongTermResult("S11", "long_term_target_dte", move, int(target_dte), new_dte, failed is None, failed, outcome.zone.n,
                              outcome.zone.sessions, outcome.zone.mean, outcome.t,
                              note=f"the zone is lots in {far[0]}: {outcome.zone.text('$')}; the rest: {outcome.other.text('$')}; after fees"))
    return out
