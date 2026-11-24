"""The features of the rule vocabulary, computed from closed bars (LEARNING-LOOP T1.3).

``vocabulary.py`` DECLARES the words a rule may use; this module COMPUTES them. Two rules hold
for every reading here, and both come from CLAUDE.md:

* **Point in time** (section 5). A reading at the instant ``t`` sees only what could have been
  read at ``t``. :class:`BarTape` serves a one-minute bar from the moment the bar book wrote its
  ``final`` line, not from the minute it covered, and :func:`compute_bar_features` additionally
  drops a bar whose minute had not ended at ``t``. No feature reads a forming bar.
* **Unknown is not zero** (section 2). A feature that cannot be read at an instant is ``None``,
  with the reason beside it in :attr:`FeatureSet.reasons`. A condition on an unknown feature does
  not hold (:func:`condition_holds`); the value is never replaced by a default.

The five-minute readings are the MACD/RSI strategy's own (``read_five``) and the chart's own
(``read_regime``), called on the same closed one-minute bars the live book serves, so a feature
cannot drift from the strategy it is named for. ``drive_adx5`` (vocabulary 3) is the opening drive's own
ADX(14), ``trend_strength_reading``, on the same closed five-minute bars the drive's chart input holds
(``interpret._drive_chart``): the number the drive records as ``od_adx``, not ``adx5``. The two differ: ``adx5`` reads
gap-adjusted closes and is unknown until the day's first five-minute bar has closed, while the drive's reads raw high, low and
close and is readable at 09:31, when it is the previous session's last value. The four session features (move from the open,
minute of the day, position in the session range, spot against the session VWAP) are new code and
are tested against hand arithmetic.

Vocabulary 4 (24 Nov 2026) adds three readings from the same closed one-minute bars, none of which reads a setting. ``ret15_pct``
and ``ret30_pct`` are TSLA's own return over the last 15 and 30 minutes, from the CLOSE of the bar stamped exactly N minutes
before the newest closed bar to that bar's close, both bars regular-session bars of today (the overnight change is ``gap_pct``,
never a return; a missing reference bar is unknown, never the nearest one). **They are unknown when the newest closed bar is more
than three minutes old** (``long_term``'s own direction bound, ``DIRECTION_MAX_BAR_AGE_BARS``); ``move_from_open_pct`` has no such
bound, and neither is to be "fixed" to match the other (``tests/test_rule_features_vocabulary_4.py`` pins both). ``gap_pct`` is
the open of the 09:30 bar over the close of the LAST regular-session bar of the previous trading day (the exchange calendar's,
never "yesterday"; its last bar must be the session's last minute, 15:59 or 12:59), in percent. Both days are placed by the
Eastern date.

**When each is known (review of 24 Nov 2026).** By the bars' stamps, ``gap_pct`` is known from 09:31:00 (the 09:30 bar's minute has
ended) and ``ret15_pct`` / ``ret30_pct`` from 09:46:00 / 10:01:00. A reader sees a bar only when the bar book has made it FINAL
(:class:`BarTape`, ``final_at``), which took 7 to 63 s after the minute on the recorded sessions of 28 Oct to 23 Nov: ``gap_pct``
is first known at about 09:31:07 and by 09:32:05 on all 18 of them (never at 09:31:05); of the 40 recorded sessions 8 have no served bar
and 8 more finalised late. A rule gated on ``gap_pct`` therefore loses its 09:31 fires, which is where about 75% of the opening
drive's first fires are. Pinned by ``tests/test_rule_features_vocabulary_4.py`` (a lagged recording read through ``BarTape.load``) and
``tests/test_rule_features_vocabulary_4_real_bars.py``.

The book features (``iv``, ``delta``) belong to the contract a picker would choose, so they are
read from that contract's row (:func:`book_feature`), honouring the row's ``*_known`` flags.
``trend5_with_position`` is the one position-relative reading, used only in an exit hold
(:func:`trend5_with_position`).
"""
from __future__ import annotations

import datetime as dt
import math
import operator
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tbot.compute.regime import Momentum, Regime, read_regime
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, is_trading_day, session_for
from tbot.shadow_learning.compute import macd_rsi, opening_drive
from tbot.shadow_learning.compute.macd_rsi import BarReading
from tbot.shadow_learning.rules import vocabulary
from tbot.storage.bar_book import BarBook, RecordedVersion

__all__ = [
    "BOOK_FEATURES", "SEED_SESSIONS", "BarTape", "FeatureSet", "book_feature",
    "compute_bar_features", "condition_holds", "conditions_hold", "trend5_with_position",
]

SEED_SESSIONS = 5
"""How many sessions of one-minute bars a reading looks back over: the live bar book's own
``_SEED_SESSIONS`` (``tests/test_rule_features.py`` holds the two equal). Fewer would make
the recursive indicators (RSI, MACD) read differently from the live ones."""

BOOK_FEATURES = ("iv", "delta")
"""The features read from a contract's row, not from the bars."""

_MINUTE = dt.timedelta(minutes=1)

_RETURN_MAX_BAR_AGE_S = 180.0
"""A trailing return is read only while the newest closed bar's stamp is at most this many seconds before ``now``: three bars on
the one-minute tape, ``long_term``'s own direction bound (``DIRECTION_MAX_BAR_AGE_BARS`` times the bar width). A vendor that
stopped advancing still answers; an old return is unknown, not the last one it had."""

_GAP_WALK_DAYS = 5
"""How many calendar days back the previous trading day is looked for: the longest run of closed days (a weekend with a Friday
or a Monday holiday, or a two-day closure) is under five."""


def _require_aware(at: dt.datetime, name: str = "now") -> None:
    if at.tzinfo is None:
        raise ValueError(f"{name} must be timezone-aware")


# ----------------------------------------------------------------------------- the bar tape
class BarTape:
    """The recorded one-minute bars of a few sessions, read once, answered point in time.

    ``BarBook.load_bars(..., as_of=t)`` returns, for each minute, the newest version whose
    ``final_at`` is at or before ``t``. Calling it once per observation would re-read the files
    several hundred times a session. This reads the versions once and answers the same question
    from memory; ``tests/test_rule_features.py`` holds the two equal at several instants.

    **The cutoff** is the frozen input's edge (plan T3.1: rows recorded no later than the close
    plus five minutes). A version first seen after it is not here, and a ``final`` line written
    after it does not count: that version stays held, as it was when the input was frozen.
    """

    def __init__(self, versions: Iterable[RecordedVersion], *, cutoff: dt.datetime) -> None:
        _require_aware(cutoff, "cutoff")
        self.cutoff = cutoff
        entries: dict[dt.datetime, list[tuple[dt.datetime, dt.datetime, Bar]]] = {}
        held = 0
        for v in versions:
            if v.first_seen > cutoff:
                continue
            if v.final_at is None or v.final_at > cutoff:
                held += 1                              # seen, never served: never returned
                continue
            entries.setdefault(v.bar.ts, []).append((v.final_at, v.first_seen, v.bar))
        self.held_versions = held
        self._by_ts = {ts: sorted(rows, key=lambda r: r[1]) for ts, rows in entries.items()}
        self._order = sorted(self._by_ts)

    @classmethod
    def load(cls, book: BarBook, symbol: str, source: str, *, as_of: dt.datetime,
             sessions: int = SEED_SESSIONS) -> BarTape:
        """Read the book's versions for the last ``sessions`` sessions visible at ``as_of``."""
        _require_aware(as_of, "as_of")
        return cls(book.load_versions(symbol, source, as_of=as_of, sessions=sessions),
                   cutoff=as_of)

    def final_lag_s(self, day: dt.date) -> tuple[float | None, float | None]:
        """``(median, largest)`` seconds between the end of each minute of ``day`` and the instant
        its bar became final, or ``(None, None)`` for a day with no bar. The live bar book
        finalises a minute within a cycle or two; a day on which it took hours (the first days of
        the recording, 28 Sep to 1 Oct 2026) is not read the way the live bot read it."""
        lags = sorted(
            (rows[0][0] - (ts + _MINUTE)).total_seconds() for ts, rows in self._by_ts.items()
            if ts.astimezone(ET).date() == day)
        if not lags:
            return None, None
        return lags[len(lags) // 2], lags[-1]

    def one_minute_at(self, at: dt.datetime) -> list[Bar]:
        """The one-minute bars a reader could have had at ``at``, oldest first."""
        _require_aware(at, "at")
        out: list[Bar] = []
        for ts in self._order:
            chosen = None
            for final_at, _first_seen, bar in self._by_ts[ts]:      # oldest first_seen first
                if final_at <= at:
                    chosen = bar                                    # the newest one wins
            if chosen is not None:
                out.append(chosen)
        return out


# ----------------------------------------------------------------------------- the features
@dataclass(frozen=True)
class FeatureSet:
    """Every bar feature at one instant, with why a missing one is missing.

    ``values`` holds all of the vocabulary's bar features; a feature that could not be read is
    ``None`` and ``reasons`` says why. ``five`` and ``regime`` are the readings the five-minute
    features came from, kept so a caller (an exit's trend hold) need not read them twice.
    """

    at: dt.datetime
    values: Mapping[str, Any]
    reasons: Mapping[str, str]
    five: BarReading
    regime: Regime
    closed_one_minute: tuple[Bar, ...]
    closed_five_minute: tuple[Bar, ...]
    last_close: float | None
    session_open_price: float | None


def _finite(*values: float | None) -> bool:
    return all(v is not None and math.isfinite(v) for v in values)


def _trailing_return_pct(today: Sequence[Bar], minutes: int, now: dt.datetime) -> tuple[float | None, str]:
    """``(percent, "")``: the newest closed bar's close over the close of the bar stamped exactly ``minutes`` earlier, both
    from ``today`` (the closed regular-session bars of today's Eastern date, oldest first). ``(None, why)`` when it cannot be
    read: no bar yet, a newest bar more than :data:`_RETURN_MAX_BAR_AGE_S` old, no bar at the exact reference stamp, or a close
    that is not finite and above zero. Never the nearest bar, never a bar of another day."""
    if not today:
        return None, "no closed regular-session bar of today yet"
    newest = today[-1]
    age = (now - newest.ts).total_seconds()
    if age > _RETURN_MAX_BAR_AGE_S:
        return None, (f"the newest closed bar is {age / 60:.1f} minutes old, past the "
                      f"{_RETURN_MAX_BAR_AGE_S / 60:.0f}-minute limit")
    want = newest.ts - dt.timedelta(minutes=minutes)
    reference = next((b for b in today if b.ts == want), None)
    if reference is None:
        return None, (f"no closed regular-session bar of today is stamped exactly {minutes} minutes before the newest "
                      f"({want.astimezone(ET):%H:%M} ET), and the nearest bar is never used")
    if not _finite(newest.close, reference.close) or newest.close <= 0.0 or reference.close <= 0.0:
        return None, "the newest bar or the bar it is measured against has no usable close"
    return (newest.close / reference.close - 1.0) * 100.0, ""


def _overnight_gap_pct(closed: Sequence[Bar], day: dt.date, open_px: float) -> tuple[float | None, str]:
    """``(percent, "")``: ``open_px`` (the open of the 09:30 bar of ``day``) over the close of the last regular-session bar of
    the previous trading day, minus one, in percent. ``(None, why)`` when the previous trading day is not found, has no bar in
    ``closed``, does not end at its session's last minute (15:59, or 12:59 on an early close), or has no usable close.

    ``closed`` is sorted oldest first, so the previous day's bars are found by walking back from the end: the one scan the
    three features share, and it stops at the first bar of the day it wants."""
    previous = None
    probe = day
    for _ in range(_GAP_WALK_DAYS):
        probe -= dt.timedelta(days=1)
        if is_trading_day(probe):
            previous = probe
            break
    if previous is None:
        return None, f"no trading day in the {_GAP_WALK_DAYS} days before {day}"
    last = None
    for bar in reversed(closed):
        bar_day = bar.ts.astimezone(ET).date()
        if bar_day > previous:
            continue
        if bar_day < previous:
            break
        if bar.is_regular_session:
            last = bar
            break
    if last is None:
        return None, f"the tape holds no regular-session bar of the previous trading day ({previous})"
    session = session_for(previous)
    final_minute = session.close - _MINUTE
    if last.ts != final_minute:
        return None, (f"the previous session's last bar is stamped {last.ts.astimezone(ET):%H:%M} ET, not "
                      f"{final_minute.astimezone(ET):%H:%M}, so its close is not known")
    if not _finite(last.close) or last.close <= 0.0:
        return None, "the previous session's last bar has no usable close"
    return (open_px / last.close - 1.0) * 100.0, ""


def _bar_features_declared() -> tuple[str, ...]:
    return tuple(name for name, f in vocabulary.FEATURES.items()
                 if f.availability == "bars" and f.scope in ("entry", "both"))


def compute_bar_features(one_minute: Sequence[Bar], *, now: dt.datetime,
                         config: Mapping[str, Any], symbol: str = "TSLA") -> FeatureSet:
    """Every bar feature of the vocabulary at ``now``, from the closed one-minute bars given.

    ``one_minute`` should be what :meth:`BarTape.one_minute_at` returned for ``now``; any bar
    whose minute had not ended is dropped here as well, so a caller cannot hand in a forming
    bar by mistake. ``config`` is the frozen configuration (the RSI and ADX periods come from
    the MACD/RSI profile built from it). Raises ``ValueError`` for a naive ``now``; never
    raises for missing data, which is a ``None`` feature with its reason.
    """
    _require_aware(now)
    closed = tuple(sorted((b for b in one_minute if b.ts + _MINUTE <= now), key=lambda b: b.ts))
    local = now.astimezone(ET)
    session = session_for(local.date())
    values: dict[str, Any] = {name: None for name in _bar_features_declared()}
    reasons: dict[str, str] = {}

    def unknown(name: str, why: str) -> None:
        values[name] = None
        reasons[name] = why

    # ---- the five-minute chart: the MACD/RSI reading and the regime, on the same closed bars
    profile = macd_rsi.profile_from_config(config, symbol)
    five_bars = macd_rsi.closed_five_minute_bars(closed, now)
    five = macd_rsi.read_five(five_bars, now, profile)
    if five.state == "ok":
        values["rsi5"] = float(five.rsi)
        values["macd_hist5"] = float(five.hist)
        values["macd_hist_slope5"] = float(five.hist - five.hist_prev)
        values["adx5"] = float(five.adx)
    else:
        why = f"the five-minute chart is {five.state}: {five.why}"
        for name in ("rsi5", "macd_hist5", "macd_hist_slope5", "adx5"):
            unknown(name, why)
    # vocabulary 3: the drive's own ADX(14), off the SAME closed five-minute bars the drive's chart input holds. A reading
    # that cannot be made is unknown (``None``), never ``adx5`` and never 0.0.
    drive_adx = opening_drive.trend_strength_reading(BarSeries(symbol, "5m", list(five_bars)), now=now,
                                                     config=dict(config))
    if drive_adx is not None and _finite(drive_adx.adx):
        values["drive_adx5"] = float(drive_adx.adx)
    else:
        unknown("drive_adx5", "the drive's own ADX(14) cannot be read from the closed five-minute bars (too few bars, "
                              "a stale or holed chart, an unusable bar, or trend_strength_enabled is off)")
    regime = read_regime(BarSeries(symbol, "5m", list(five_bars)), now=now, source="webull")
    if regime.is_known:
        values["momentum_regime"] = regime.momentum.value
    else:
        unknown("momentum_regime",
                regime.notes[0] if regime.notes else "the chart could not be read")

    # ---- the session features
    in_session = session is not None and session.open <= local < session.close
    if in_session:
        values["minute_of_day"] = (local - session.open.astimezone(ET)).total_seconds() / 60.0
    else:
        unknown("minute_of_day", "the market is not in session at this instant")
    today = [b for b in closed
             if b.is_regular_session and b.ts.astimezone(ET).date() == local.date()]
    open_bar = (None if session is None else next(
        (b for b in today if b.ts.astimezone(ET) == session.open.astimezone(ET)), None))
    open_px = None if open_bar is None else open_bar.open
    last = today[-1].close if today else None
    session_names = ("move_from_open_pct", "session_range_pos", "vwap_gap_pct")
    if not in_session:
        for name in session_names:
            unknown(name, "the market is not in session at this instant")
    elif open_bar is None or not _finite(open_px) or open_px <= 0.0:
        for name in session_names:
            unknown(name, "no closed bar stamped at the official open, so the session cannot "
                          "be measured from it")
    elif not _finite(last) or last <= 0.0:
        for name in session_names:
            unknown(name, "the newest closed bar has no usable close")
    else:
        values["move_from_open_pct"] = (last - open_px) / open_px * 100.0
        highs, lows = [b.high for b in today], [b.low for b in today]
        if not _finite(*highs, *lows):
            unknown("session_range_pos", "a bar of the session has no usable high or low")
        else:
            hi, lo = max(highs), min(lows)
            if hi <= lo:
                unknown("session_range_pos", "the session's high and low are the same price")
            else:
                values["session_range_pos"] = (last - lo) / (hi - lo)
        volumes = [b.volume for b in today]
        if not _finite(*volumes) or any(v < 0 for v in volumes):
            unknown("vwap_gap_pct", "a bar of the session has an unknown volume, so the VWAP "
                                    "is not known")
        elif sum(volumes) <= 0.0:
            unknown("vwap_gap_pct", "no volume has traded this session")
        elif not _finite(*highs, *lows):
            unknown("vwap_gap_pct", "a bar of the session has no usable high or low")
        else:
            vwap = (sum(((b.high + b.low + b.close) / 3.0) * b.volume for b in today)
                    / sum(volumes))
            values["vwap_gap_pct"] = (last - vwap) / vwap * 100.0
    # ---- vocabulary 4: ret15_pct, ret30_pct, gap_pct (closed one-minute bars only; no setting is read)
    new_names = ("ret15_pct", "ret30_pct")
    if not in_session:
        for name in (*new_names, "gap_pct"):
            unknown(name, "the market is not in session at this instant")
    else:
        for name, minutes in (("ret15_pct", 15), ("ret30_pct", 30)):
            value, why = _trailing_return_pct(today, minutes, now)
            if value is None:
                unknown(name, why)
            else:
                values[name] = value
        if open_bar is None or not _finite(open_px) or open_px <= 0.0:
            unknown("gap_pct", "no closed bar stamped at the official open (the 09:30 bar closes at 09:31), so there is no "
                               "open to measure the gap from")
        else:
            gap, why = _overnight_gap_pct(closed, local.date(), open_px)
            if gap is None:
                unknown("gap_pct", why)
            else:
                values["gap_pct"] = gap
    return FeatureSet(at=now, values=values, reasons=reasons, five=five, regime=regime,
                      closed_one_minute=closed, closed_five_minute=tuple(five_bars),
                      last_close=last if in_session else None,
                      session_open_price=open_px)


# ---------------------------------------------------------------------- the book features
def book_feature(name: str, quote: Any) -> float | None:
    """``iv`` or ``delta`` of a contract's row, or ``None`` when the row does not know it.

    ``quote`` is a recorded row (``BookQuote``) or a ``OptionQuote``. ``iv`` is the volatility
    only when the row says somebody solved it (``iv_known`` True): a 0.0 beside a False or
    missing flag is the recorder's placeholder. ``delta`` is the absolute delta, and a delta of
    exactly 0.0 beside an unsolved volatility is the same placeholder, so it is unknown too.
    """
    if name not in BOOK_FEATURES:
        raise KeyError(f"{name!r} is not a book feature; the book features are "
                       f"{list(BOOK_FEATURES)}")
    solved = getattr(quote, "iv_known", None) is True
    if name == "iv":
        iv = getattr(quote, "iv", None)
        return float(iv) if solved and _finite(iv) else None
    delta = getattr(quote, "delta", None)
    if not _finite(delta):
        return None
    if delta == 0.0 and not solved:
        return None
    return abs(float(delta))


# ------------------------------------------------------------------------ conditions
_OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge,
        "==": operator.eq, "!=": operator.ne}


def condition_holds(cond: Mapping[str, Any], values: Mapping[str, Any]) -> tuple[bool, str]:
    """Whether one ``{feature, op, value}`` holds, and in words why or why not.

    A feature that is missing from ``values`` or ``None`` makes the condition **not hold**,
    whatever the operator says: "RSI is not above 30" is not true of an RSI nobody read.
    """
    name, op, want = cond["feature"], cond["op"], cond["value"]
    if name not in values:
        return False, f"{name} was not computed here"
    got = values[name]
    if got is None:
        return False, f"{name} is unknown"
    holds = bool(_OPS[op](got, want))
    return holds, f"{name} {got!r} {op} {want!r} is {'true' if holds else 'false'}"


def conditions_hold(conds: Sequence[Mapping[str, Any]], values: Mapping[str, Any]
                    ) -> tuple[bool, list[str]]:
    """Every condition must hold; the words of each one that did not."""
    failed = []
    for cond in conds:
        holds, why = condition_holds(cond, values)
        if not holds:
            failed.append(why)
    return not failed, failed


def trend5_with_position(regime: Regime, side: str) -> bool | None:
    """Whether the closed five-minute trend still agrees with a lot's side.

    ``side`` is ``"C"`` (a call: agrees when momentum is rising) or ``"P"`` (a put: agrees when
    it is falling). Flat does not agree. An unreadable chart is ``None``, never ``False``.
    """
    if side not in ("C", "P"):
        raise ValueError(f"side must be 'C' or 'P', got {side!r}")
    if regime.momentum is Momentum.UNKNOWN:
        return None
    return regime.momentum is (Momentum.RISING if side == "C" else Momentum.FALLING)
