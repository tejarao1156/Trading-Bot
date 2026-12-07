"""The practice copy of "sell at the MACD gap's maximum": a watch-only exit, graded each evening beside the live exit (GAP-MAX-SHADOW, 7 Dec 2026).

THE QUESTION. He asked to see what would happen if the bot sold a ``long_term`` lot when the MACD histogram (the "gap") reaches its maximum and starts to shrink
("not just 1 minute graph, it has to look at 5, 10, 15, everything"). The research of 6 Dec 2026 (``docs/audit/research/gap-max-practice-copy-2026-12-06.md``, R-G,
family C) found that on 1 and 5 minutes the rung cuts winners and is worse than the live exit on every sample; on 15 and 30 minutes it seldom fires. That history is
in sample and is not his live exit. This module runs the rung as a PRACTICE COPY from Mon 7 Dec 2026: every evening, for every ``long_term`` lot, it replays the live
exit with ONE more exit (the earlier wins) and prints what the practice would have made beside what the live exit made. Nothing here sells anything.

WHAT THE RUNG IS. ``x_t = side x MACD histogram`` of the k-minute bar ``t`` (side +1 for a call, -1 for a put). **P1**, "the first peak": the first decision bar ``t``
with ``x_t < x_(t-1)`` and ``x_(t-1) >= x_(t-2)`` (a local peak at ``t-1``, confirmed by one lower bar). Only k-bars that END after the fill are decision bars; the
reference bar is the newest k-bar that had ended at the fill. A bar whose histogram is unknown (an indicator still in warm-up, or a bar the bot could not read) never
fires and is never read as zero. The rung's instant is the instant the bot HAD that reading (``known_at``), never the bar's end when the bar was final later.

THE FAMILY (fixed here, before any session it judges). ``GM_ALL``: the gap has peaked on ALL of 1, 5 and 15 minutes (the instant is the LATEST of the three first
peaks; no peak on one of them: no rung). ``GM_5``: the first peak on 5 minutes. These two are the family K = 2 and the only members that are judged. ``GM_1``,
``GM_10``, ``GM_15``, ``GM_30`` and ``GM_5P`` (the rung fires only when the lot is in profit at that point) are DESCRIPTIVE lines: never judged, never ranked.
Mode ADD only: every live exit stays and the earlier one wins. ALONE (the rung with no stop) is NOT built: its worst trade on the tape is -409 to -1,210 bp.
A later family of rungs (a custom target from the size of the gap, a sell-price enhancement) is a NEW family under its own tag; it never changes this tag.

THE PRE-REGISTERED JUDGING RULE (committed 7 Dec 2026 before the first session it judges; changing any constant is a new ``RULE_TAG``, a new ``gm_version()`` and a
new count). Unit: a ``long_term`` lot opened from Mon 7 Dec 2026 on the Webull venue, replayed completely, whose recomputed histogram equals the one the bot
wrote on the order (parity). Looks at 30 and 60 independent windows, which must lie on 15 clean sessions (not degraded, the host clock read ok). One-sided alpha 0.025
a look; Holm over K = 2 with p = 1 for a member that has no p-value. "Helps" needs: the mean paired difference past zero after Holm on the next fill; the same sign on
the deciding-bid fill; losses, the worst lot and the worst day no worse; the bound holds with each session left out, in each half, without the largest lot, and on the lots
the rules sold (his hand Sells apart). "Hurts" is the mirror. A pass is a PROPOSAL for his word and changes nothing live. Insufficient evidence prints "not read yet".

Offline research code: not loaded by the bot, no order, no setting, no schema, no write (the review script writes the day files). Reads: the bot's own bar files (each
final minute bar with the instant it became final) and a bounded tail of its log. Hindsight on recorded fresh bids, one a cycle: a replay is not a fill model.
Not claimed: any edge. The history says the rung loses money on 1 and 5 minutes and seldom fires on 15 and 30; the most likely result is "no pass" (R-G section 7).

PART E, HIS CUSTOM SELL PRICE (family ``tp-gap-E1``, 7 Dec 2026; design: ``docs/audit/research/gap-max-part-e-2026-12-06.md`` section 8). He asked, 6 Dec 2026, 23:37:41 ET:
"it knows how big the gap is so that it can understand how good the swing is, right? Depending upon it, we can have a custom sell price." The practice copy sets, at
the buy, a take-profit target T from the size of the MACD gap (``HG_k`` = side x histogram / ATR14 of the same k-bars) and from RSI's distance from 50 (``RG_k`` = side x
(RSI14 - 50)) on the newest k-bar the bot HAD at the buy. The stop, the profit floor and the same-day sale are the live ones; only the target changes
(``evening_arms.replay(lot, overrides={"long_term_take_profit_fraction": T})``). Judged, K = 2: ``TG_HG5`` (the tercile of HG5, map UP: 10 / 15 / 20%) and ``TG_BOTH5`` (HG5
and RG5 together: 20% when both are high, 10% when both are low, else 15%). The other forms are descriptive: never judged, never ranked. An unknown reading sets the control's
15% and is counted. This family has its OWN count: it is never pooled with ``GM_*`` (a target arm and a peak-rung arm answer two questions; a combined arm would be a new
pre-registered test) and never with ``tp-shadow-A1``. The cut points were fitted by the research (R-G part E, ``out/E_cuts.json`` and ``out/E1b_hp_cuts.json``) on the TRAIN tape
F2 entries (4 Sep 2018 to 31 Dec 2022) on Sun 6 Dec 2026; they are pinned here and never refitted on live lots (a refit is a new tag). ATR14 is R-D's ``rd_lib.atr14``: the mean true
range of the last 14 k-bars of one continuous k-bar series (prior sessions then today); a test holds it equal to that formula. A changed cut point, map or tag is a new
``tp_version()`` and a new count. E3 (the fill-quality line) is descriptive only: what the spread cost on the real fills, never a saving.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tbot.data.bars import Bar
from tbot.market_calendar import ET
from tbot.paper_trading.compute import multi_tf_rule as _rule
from tbot.research import evening_arms as ea
from tbot.risk.long_term_take_profit import TAKE_PROFIT_KEY

__all__ = [
    "ALPHA",
    "BOTH_HIGH_T",
    "BOTH_LOW_T",
    "CONTROL_T",
    "DESCRIPTIVE",
    "FAMILY",
    "FIRST_COUNTED_DAY",
    "FRESH_AGE_S",
    "GATE_TIMEFRAMES",
    "LABEL",
    "LOOKS",
    "MIN_CLEAN_SESSIONS",
    "PARITY_TOLERANCE",
    "REASON_PREFIX",
    "RULE_TAG",
    "RUNGS",
    "TIMEFRAMES",
    "TITLE",
    "TP_CUTS",
    "TP_DESCRIPTIVE",
    "TP_FAMILY",
    "TP_MAPS",
    "TP_TAG",
    "TP_TARGETS",
    "TP_T_MAX",
    "TP_T_MIN",
    "FinalBar",
    "GapMaxReport",
    "GapPeakRung",
    "HistSeries",
    "LogRead",
    "Move",
    "Parity",
    "Peak",
    "PracticeLot",
    "RungOutcome",
    "RungSpec",
    "SeriesPoint",
    "SpotLine",
    "TargetLot",
    "TargetOutcome",
    "TargetSpec",
    "atr14",
    "bars_known_at",
    "build_report",
    "buy_readings",
    "check_parity",
    "check_target",
    "evaluate_day",
    "evaluate_lot",
    "evaluate_target",
    "fill_given_up",
    "fill_lines",
    "gm_version",
    "holm_p",
    "judge",
    "load_entry_rules",
    "load_fills",
    "load_finals",
    "load_prior",
    "overnight_move",
    "paired_lots",
    "paired_targets",
    "parse_spot_lines",
    "peaks",
    "read_log_since",
    "rung",
    "rung_instants",
    "side_of",
    "target_for",
    "target_spec",
    "tercile",
    "tp_version",
]

RULE_TAG = "gm-rules-1"
"""The tag of this family of rungs and of its walk. Bumped by hand when the walk's own logic changes; a later family of rungs gets its own tag and never moves this one."""
TIMEFRAMES = (1, 5, 10, 15, 30)
"""The minutes of the bars the histogram is read on (the gate's ``DISPLAY_TIMEFRAMES``)."""
GATE_TIMEFRAMES = (1, 5, 15)
"""The three timeframes of the F2 gate: ``GM_ALL`` needs a peak on all of them."""
REASON_PREFIX = "gm_gap_peak_"
"""The exit reason of the practice rung is this prefix and the rung's name in lower case. It never starts with ``long_term_``, so no ledger view takes it for a real exit."""
FRESH_AGE_S = 30.0
"""A path point is fresh for the rung when its quote is at most this old (the exits' own bound)."""
PARITY_TOLERANCE = 1e-9
"""The recomputed histogram equals the one on the order when it differs by at most this, relative to ``max(1, |value|)``."""

LOOKS = (30, 60)
"""The two pre-registered looks, in independent windows."""
MIN_CLEAN_SESSIONS = 15
"""The judged windows must lie on this many clean sessions."""
ALPHA = 0.025
"""One-sided alpha at each look; Holm runs over the K = 2 family."""
FIRST_COUNTED_DAY = dt.date(2026, 12, 7)
"""Lots opened before this day are history: never counted."""
BARS_SLACK_MIN = 2.0
"""The bar record may end this many minutes before the live exit (the last bar's end, the exit's own lag) and the lot is still read. Not part of any version: it is a data-check bound, not a rule."""
TOUCH_MAX_GAP_S = 15.0
"""A recorded touch counts for a fill only when the option-book snapshot it came from lies within this many seconds of the fill (``fill.touch_gap_s``, either sign). A descriptive bound of the fill
line (E3), not a rule: it is in no version."""
LOG_MAX_BYTES = 400_000_000
"""The most of the bot's log that is read, backwards from its end, to reach the pre-market."""


@dataclass(frozen=True, slots=True)
class RungSpec:
    """One practice rung. ``kind`` is ``one`` (the first peak on ``ks[0]``) or ``all`` (the latest of the first peaks on every k of ``ks``); ``require_profit`` makes the rung fire only when the bid is above the price paid."""

    name: str
    kind: str
    ks: tuple[int, ...]
    require_profit: bool = False
    judged: bool = False


RUNGS: tuple[RungSpec, ...] = (
    RungSpec("GM_ALL", "all", GATE_TIMEFRAMES, False, True),
    RungSpec("GM_5", "one", (5,), False, True),
    RungSpec("GM_1", "one", (1,)),
    RungSpec("GM_10", "one", (10,)),
    RungSpec("GM_15", "one", (15,)),
    RungSpec("GM_30", "one", (30,)),
    RungSpec("GM_5P", "one", (5,), True),
)
"""Every rung of the family ``gm-rules-1``. A new rung is a new family."""
FAMILY = tuple(r.name for r in RUNGS if r.judged)
"""The judged members (K = 2). ``('GM_ALL', 'GM_5')``."""
DESCRIPTIVE = tuple(r.name for r in RUNGS if not r.judged)


def rung(name: str) -> RungSpec:
    """The rung called ``name``; ``KeyError`` for a name that is not in the family."""
    for spec in RUNGS:
        if spec.name == name:
            return spec
    raise KeyError(name)


def gm_version() -> str:
    """``gm`` plus the first 8 hex of a hash of every constant that defines a rung and of the judging rule: a changed definition is a new version, and the count restarts."""
    parts = {
        "tag": RULE_TAG, "timeframes": list(TIMEFRAMES), "gate": list(GATE_TIMEFRAMES), "prefix": REASON_PREFIX, "fresh": FRESH_AGE_S,
        "parity": PARITY_TOLERANCE, "looks": list(LOOKS), "sessions": MIN_CLEAN_SESSIONS, "alpha": ALPHA, "first": FIRST_COUNTED_DAY.isoformat(),
        "rungs": [[r.name, r.kind, list(r.ks), r.require_profit, r.judged] for r in RUNGS],
    }
    return "gm" + hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:8]


# ----------------------------------------------------------------------------------------------------------------- Part E: his custom sell price
TP_TAG = "tp-gap-E1"
"""The tag of the target family. A changed cut point, map or form is a NEW tag (``tp-gap-E2``): it never moves this one."""
CONTROL_T = 0.15
"""The live take-profit (``long_term_take_profit_fraction``): the control, and the target an unknown reading sets."""
TP_T_MIN = 0.05
TP_T_MAX = 0.30
"""The setting's range. The live reader (``profile_from_config``) silently reads a value outside it as 0.15, so a target outside it is refused here."""
BOTH_HIGH_T = 0.20
BOTH_LOW_T = 0.10
"""``BOTH``: 20% when the gap and RSI are both in the high tercile, 10% when both are in the low tercile, else 15%."""

TP_MAPS: dict[str, tuple[float, float, float]] = {
    "UP": (0.10, 0.15, 0.20),
    "UPW": (0.05, 0.15, 0.30),
    "DOWN": (0.20, 0.15, 0.10),
}
"""The target for the (low, mid, high) tercile of a measure, as a fraction of the premium. UP is his reading (a bigger gap, a higher target); UPW is the wide one; DOWN is the sign check."""

TP_CUTS: dict[str, tuple[float, float]] = {
    "HG1": (0.059018177880196386, 0.20213444072240458),
    "HG5": (0.1453445252994383, 0.31449565586893),
    "HG10": (0.14837682757753054, 0.30218417648999585),
    "HG15": (0.10429214643009156, 0.2844826784231214),
    "HG30": (0.005244510004232578, 0.19851384803152325),
    "RG1": (13.187242834296976, 19.230396187020972),
    "RG5": (13.494084639506305, 20.483502947579556),
    "RG10": (9.969775058292, 18.950261445236777),
    "RG15": (7.375655785664977, 18.23941733110698),
    "RG30": (-0.82586314022955, 13.813498265874113),
    "HP1": (0.00018993323416308165, 0.0006118737359913476),
    "HP5": (0.0008859424241683535, 0.0024709056517866197),
    "HP15": (0.0011276514889620023, 0.0031714168080412414),
}
"""The 33rd and 67th percentiles of each measure over the TRAIN F2 entries (tape, 4 Sep 2018 to 31 Dec 2022), fitted by the research of 6 Dec 2026: ``HG*`` and ``RG*`` from
``out/E_cuts.json`` (``rg_e.py``), ``HP*`` from ``out/E1b_hp_cuts.json`` (``rg_e2.py``). A value at or under the first cut is the LOW tercile, at or under the second the MID, above it the HIGH one
(the research's ``<=``). Never refitted on live lots."""


@dataclass(frozen=True, slots=True)
class TargetSpec:
    """One target form. ``measure`` is ``HG``, ``RG``, ``HP`` (a map of one measure on ``k``), ``BOTH`` (HG and RG on ``k`` together) or ``FIXED`` (the constant ``fixed``)."""

    name: str
    measure: str
    k: int | None
    map: str | None
    judged: bool = False
    fixed: float | None = None


TP_TARGETS: tuple[TargetSpec, ...] = (
    TargetSpec("TG_HG5", "HG", 5, "UP", True),
    TargetSpec("TG_BOTH5", "BOTH", 5, "UP", True),
    TargetSpec("TG_HG1", "HG", 1, "UP"),
    TargetSpec("TG_HG10", "HG", 10, "UP"),
    TargetSpec("TG_HG15", "HG", 15, "UP"),
    TargetSpec("TG_HG30", "HG", 30, "UP"),
    TargetSpec("TG_RG1", "RG", 1, "UP"),
    TargetSpec("TG_RG5", "RG", 5, "UP"),
    TargetSpec("TG_RG10", "RG", 10, "UP"),
    TargetSpec("TG_RG15", "RG", 15, "UP"),
    TargetSpec("TG_RG30", "RG", 30, "UP"),
    TargetSpec("TG_HP1", "HP", 1, "UP"),
    TargetSpec("TG_HP5", "HP", 5, "UP"),
    TargetSpec("TG_HP15", "HP", 15, "UP"),
    TargetSpec("TG_BOTH1", "BOTH", 1, "UP"),
    TargetSpec("TG_BOTH15", "BOTH", 15, "UP"),
    TargetSpec("TG_HG5_UPW", "HG", 5, "UPW"),
    TargetSpec("TG_HG5_DOWN", "HG", 5, "DOWN"),
    TargetSpec("TG_T30", "FIXED", None, None, False, 0.30),
)
"""Every target form of the family ``tp-gap-E1``. ``TG_T30`` is one line, "not in tp-shadow-A1"; a fixed 10% and 20% are not repeated (A1 grades them)."""
TP_FAMILY = tuple(t.name for t in TP_TARGETS if t.judged)
"""The judged members (K = 2): ``('TG_HG5', 'TG_BOTH5')``. The 5-minute timeframe is chosen by rule (the middle of the gate's three), not by the results."""
TP_DESCRIPTIVE = tuple(t.name for t in TP_TARGETS if not t.judged)


def target_spec(name: str) -> TargetSpec:
    """The target form called ``name``; ``KeyError`` for a name that is not in the family."""
    for spec in TP_TARGETS:
        if spec.name == name:
            return spec
    raise KeyError(name)


def tp_version() -> str:
    """``tp`` plus the first 8 hex of a hash of every constant of the target family (tag, cut points, maps, forms, range) and of the judging rule: a changed one is a new version."""
    parts = {
        "tag": TP_TAG, "control": CONTROL_T, "range": [TP_T_MIN, TP_T_MAX], "both": [BOTH_LOW_T, BOTH_HIGH_T],
        "maps": {k: list(v) for k, v in TP_MAPS.items()}, "cuts": {k: list(v) for k, v in TP_CUTS.items()},
        "targets": [[t.name, t.measure, t.k, t.map, t.judged, t.fixed] for t in TP_TARGETS],
        "looks": list(LOOKS), "sessions": MIN_CLEAN_SESSIONS, "alpha": ALPHA, "first": FIRST_COUNTED_DAY.isoformat(),
    }
    return "tp" + hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:8]


# ================================================================================================================ point-in-time bars and the histogram series
@dataclass(frozen=True, slots=True)
class FinalBar:
    """One version of a one-minute bar and the instant it became final in the bot's bar book (``first_seen`` is when the bot first saw this version)."""

    bar: Bar
    final_at: dt.datetime
    first_seen: dt.datetime | None = None


def bars_known_at(finals: Sequence[FinalBar], instant: dt.datetime, *, before: dt.datetime | None = None) -> list[Bar]:
    """The minute bars the bot HAD at ``instant``: for each minute the newest version whose ``final_at`` is not after it, oldest first. ``before`` keeps only bars that open before it."""
    best: dict[dt.datetime, FinalBar] = {}
    for f in finals:
        if f.final_at > instant or (before is not None and f.bar.ts >= before):
            continue
        cur = best.get(f.bar.ts)
        if cur is None or f.final_at >= cur.final_at:
            best[f.bar.ts] = f
    return [best[ts].bar for ts in sorted(best)]


@dataclass(frozen=True, slots=True)
class SeriesPoint:
    """One k-minute bar of today: its index ``j`` (0 = the 09:30 bar), its END, the instant the bot had it (``known_at``), and its MACD histogram, RSI, ATR14 and close (``None`` = unknown)."""

    j: int
    bar_end: dt.datetime
    known_at: dt.datetime
    hist: float | None
    rsi: float | None = None
    atr: float | None = None
    close: float | None = None


class HistSeries:
    """The k-minute series of one session, point in time. Built lazily from the recorded final bars (``build``) or handed explicit points (``from_points``, for tests)."""

    __slots__ = ("_compute", "_n", "_open", "_points", "k")

    def __init__(self, k: int, n: int, points: dict[int, SeriesPoint] | None = None, compute: Callable[[int], SeriesPoint | None] | None = None,
                 session_open: dt.datetime | None = None) -> None:
        self.k, self._n, self._points, self._compute, self._open = k, n, points if points is not None else {}, compute, session_open

    @classmethod
    def from_points(cls, k: int, points: Sequence[SeriesPoint]) -> HistSeries:
        return cls(k, len(points), {p.j: p for p in points})

    @classmethod
    def build(cls, finals: Sequence[FinalBar], prior: Sequence[Any], session_open: dt.datetime, session_close: dt.datetime, k: int) -> HistSeries:
        prior = tuple(prior)                 # one tuple object for the whole series: the gate's prior-data cache is keyed on it
        minutes = max(0, int((session_close - session_open).total_seconds() // 60))
        first_final: dict[dt.datetime, dt.datetime] = {}
        for f in finals:
            cur = first_final.get(f.bar.ts)
            if cur is None or f.final_at < cur:
                first_final[f.bar.ts] = f.final_at

        def compute(j: int) -> SeriesPoint | None:
            start = session_open + dt.timedelta(minutes=j * k)
            end = session_open + dt.timedelta(minutes=(j + 1) * k)
            stamps = [start + dt.timedelta(minutes=i) for i in range(k)]
            if any(s not in first_final for s in stamps):
                return SeriesPoint(j, end, end, None)              # a minute of this bar never arrived: unknown, never a made-up bar
            known = max(end, *(first_final[s] for s in stamps))
            bars = bars_known_at(finals, known)
            try:
                got = _rule.timeframe_readings(bars, prior, session_open, session_close, end, 0, ks=(k,))[0]
            except ValueError:
                return SeriesPoint(j, end, known, None)
            if got.bar_end != end:
                return SeriesPoint(j, end, known, None)
            return SeriesPoint(j, end, known, got.macd_hist, got.rsi, None, got.close)

        return cls(k, minutes // k, None, compute, session_open)

    @property
    def n(self) -> int:
        return self._n

    def point(self, j: int) -> SeriesPoint | None:
        if j < 0 or j >= self._n:
            return None
        if j not in self._points:
            self._points[j] = self._compute(j) if self._compute is not None else None            # type: ignore[assignment]
        return self._points[j]

    def by_end(self, bar_end: dt.datetime) -> SeriesPoint | None:
        if self._open is not None:
            delta = (bar_end - self._open).total_seconds() / 60.0
            if delta <= 0 or delta % self.k:
                return None
            return self.point(int(delta // self.k) - 1)
        for p in self._points.values():
            if p.bar_end == bar_end:
                return p
        return None


def side_of(occ_symbol: str) -> int | None:
    """+1 for a call, -1 for a put, ``None`` for a symbol that is neither."""
    m = re.fullmatch(r"[A-Z]{1,6}\d{6}([CP])\d{8}", str(occ_symbol or ""))
    return None if m is None else (1 if m.group(1) == "C" else -1)


@dataclass(frozen=True, slots=True)
class Peak:
    """A first-peak confirmation: the decision bar ``j``, its END, and the instant the bot had all three bars the peak reads."""

    j: int
    bar_end: dt.datetime
    instant: dt.datetime


def peaks(series: HistSeries, side: int, fill: dt.datetime, *, first_only: bool = True) -> list[Peak]:
    """P1 on ``x = side x histogram``: decision bars are those that END after the fill; ``x_t < x_(t-1)`` and ``x_(t-1) >= x_(t-2)``; all three read within today's bars
    (``t >= 2``); an unknown histogram never fires."""
    out: list[Peak] = []
    for t in range(2, series.n):
        cur = series.point(t)
        if cur is None or cur.bar_end <= fill:
            continue
        a, b = series.point(t - 1), series.point(t - 2)
        if a is None or b is None or cur.hist is None or a.hist is None or b.hist is None:
            continue
        xt, x1, x2 = side * cur.hist, side * a.hist, side * b.hist
        if xt < x1 and x1 >= x2:
            out.append(Peak(t, cur.bar_end, max(cur.known_at, a.known_at, b.known_at)))
            if first_only:
                break
    return out


def rung_instants(spec: RungSpec, series_by_k: Mapping[int, HistSeries] | None, side: int, fill: dt.datetime) -> tuple[dt.datetime, ...]:
    """The instants at which ``spec`` may fire (sorted). ``all``: the LATEST first peak, and none when any timeframe has no series or no peak."""
    if not series_by_k:
        return ()
    if spec.kind == "all":
        inst = []
        for k in spec.ks:
            s = series_by_k.get(k)
            found = [] if s is None else peaks(s, side, fill)
            if not found:
                return ()
            inst.append(found[0].instant)
        return (max(inst),)
    s = series_by_k.get(spec.ks[0])
    if s is None:
        return ()
    return tuple(p.instant for p in peaks(s, side, fill, first_only=not spec.require_profit))


@dataclass(frozen=True, slots=True)
class RungDecision:
    reason: str
    detail: str


class GapPeakRung:
    """The extra exit handed to ``evening_arms.replay(extra_rung=)``. It fires at the first FRESH, two-sided point at or after an instant, once for each instant; a stale, unaged,
    one-sided or non-finite bid is not a point and does not use up the instant."""

    def __init__(self, instants: Sequence[dt.datetime], *, name: str, require_profit: bool = False) -> None:
        self._pending = sorted(instants)
        self.name = name
        self.require_profit = require_profit
        self.reason = REASON_PREFIX + name.lower()

    def __call__(self, *, now: dt.datetime, entry_price: float, printed_bid: float | None, quote_age_s: float | None) -> RungDecision | None:
        if not self._pending or self._pending[0] > now:
            return None
        bid, age = printed_bid, quote_age_s
        if bid is None or age is None or not (math.isfinite(bid) and math.isfinite(age)) or bid <= 0.0 or age < 0.0 or age > FRESH_AGE_S:
            return None
        self._pending = [i for i in self._pending if i > now]
        if self.require_profit and not bid > entry_price:
            return None
        return RungDecision(self.reason, f"the MACD gap's first peak ({self.name}) was confirmed; a practice sale at a fresh bid of ${bid:.2f}")


@dataclass(frozen=True, slots=True)
class Parity:
    ok: bool | None
    checked: int
    why: str | None


def check_parity(series_by_k: Mapping[int, HistSeries] | None, rule_record: Mapping[str, Any] | None) -> Parity:
    """The recomputed histogram and RSI against the readings the gate wrote on the order. ``ok`` None: no record to hold the series to (unknown, never a pass)."""
    readings = rule_record.get("readings") if isinstance(rule_record, Mapping) else None
    if not readings or not isinstance(readings, (list, tuple)):
        return Parity(None, 0, "the order has no record of the gate's readings (rule.readings): parity cannot be checked")
    checked = 0
    for r in readings:
        k = r.get("k")
        s = (series_by_k or {}).get(k)
        try:
            end = dt.datetime.fromisoformat(str(r.get("bar_end")))
        except ValueError:
            return Parity(False, checked, f"k={k}: the recorded bar_end {r.get('bar_end')!r} is not a time")
        pt = None if s is None or end.tzinfo is None else s.by_end(end)
        if pt is None:
            return Parity(False, checked, f"k={k}: no bar of ours ends at the recorded bar_end {r.get('bar_end')}")
        compared = False
        for name, ours, scale in (("macd_hist", pt.hist, 1.0), ("rsi", pt.rsi, 1e3)):
            rec = r.get(name)
            if rec is None:
                continue
            if ours is None or abs(float(rec) - ours) > PARITY_TOLERANCE * max(1.0, abs(float(rec))) * scale:
                return Parity(False, checked, f"k={k}: {name} recorded {rec} against ours {ours}")
            compared = compared or name == "macd_hist"
        checked += 1 if compared else 0
    if checked == 0:
        return Parity(None, 0, "no reading to compare: the order's record holds no histogram value to hold our series to (unknown, never a pass)")
    return Parity(True, checked, None)


# ================================================================================================================ one lot
@dataclass(frozen=True, slots=True)
class RungOutcome:
    name: str
    fired: bool
    instants: tuple[dt.datetime, ...]
    replay: ea.Replay | None
    d_next: float
    d_same: float


@dataclass(frozen=True, slots=True)
class PracticeLot:
    lot: ea.ArmLot
    side: int | None
    live: ea.Replay | None
    rungs: dict[str, RungOutcome] | None
    judged: bool
    left_out_why: str | None
    parity: Parity | None = None


def _delta(lot: ea.ArmLot, live: ea.Replay, arm: ea.Replay, model: str) -> float:
    a, b = arm.dollars(lot, model), live.dollars(lot, model)
    return 0.0 if a is None or b is None else round(a - b, 2)


def evaluate_lot(lot: ea.ArmLot, series_by_k: Mapping[int, HistSeries] | None, rule_record: Mapping[str, Any] | None, *, coverage_end: dt.datetime | None = None,
                 session_close: dt.datetime | None = None) -> PracticeLot:
    """Replay the lot through the live exit (the control) and through the live exit plus each practice rung. The lot is JUDGED only when the live replay is complete, the series exist and
    the recomputed readings equal the order's record. The rungs are computed whenever the live replay is complete and a series exists (descriptive use).

    ``coverage_end`` is the end of the newest one-minute bar the bot recorded that day (``None``: not checked). A lot whose bars stop before the live exit (or before the end of its
    session, when it is held longer) is NOT judged: 'the rung did not fire' is not known there, and a lot with d = 0.00 would say it was."""
    side = side_of(lot.occ_symbol)
    live = ea.replay(lot)
    if side is None:
        return PracticeLot(lot, None, live, None, False, "the contract's right (call or put) cannot be read")
    if not series_by_k:
        return PracticeLot(lot, side, live, None, False, "no bar series: the bar book has no bar of the day after the fill (unknown, not 'no change')")
    why = None if live.complete else f"the live replay is incomplete: {live.why}"
    if why is None and coverage_end is not None and live.exit is not None:
        needed = live.exit.decided_at if session_close is None else min(live.exit.decided_at, session_close)
        if coverage_end < needed - dt.timedelta(minutes=BARS_SLACK_MIN):
            why = (f"bars missing after the fill: the bot's bar record ends at {coverage_end.astimezone(ET):%H:%M} ET and the live exit was decided at "
                   f"{live.exit.decided_at.astimezone(ET):%H:%M} ET (unknown, not 'no change')")
    rungs: dict[str, RungOutcome] = {}
    for spec in RUNGS:
        inst = rung_instants(spec, series_by_k, side, lot.opened_at)
        if not live.complete or not inst:
            rungs[spec.name] = RungOutcome(spec.name, False, inst, live, 0.0, 0.0)
            continue
        arm = ea.replay(lot, extra_rung=GapPeakRung(inst, name=spec.name, require_profit=spec.require_profit))
        fired = bool(arm.complete and arm.exit is not None and str(arm.exit.reason).startswith(REASON_PREFIX))
        if not fired:
            arm = live
        rungs[spec.name] = RungOutcome(spec.name, fired, inst, arm, _delta(lot, live, arm, "next") if fired else 0.0,
                                       _delta(lot, live, arm, "same") if fired else 0.0)
    parity = check_parity(series_by_k, rule_record)
    if why is None and parity.ok is not True:
        why = parity.why or "parity with the order's record is not shown"
    return PracticeLot(lot, side, live, rungs, why is None, why, parity)


def paired_lots(outcomes: Sequence[PracticeLot], name: str) -> list[ea.PairedLot]:
    """``ea.PairedLot`` rows of the JUDGED lots for rung ``name`` (``live_*`` without the rung, ``arm_*`` with it); a lot the rung did not touch is paired with itself (d = 0)."""
    out = []
    for o in outcomes:
        if not o.judged or o.rungs is None or o.live is None:
            continue
        r = o.rungs.get(name)
        if r is None or r.replay is None:
            continue
        ln, an = o.live.dollars(o.lot, "next"), r.replay.dollars(o.lot, "next")
        ls, as_ = o.live.dollars(o.lot, "same"), r.replay.dollars(o.lot, "same")
        if None in (ln, an, ls, as_):
            continue
        out.append(ea.PairedLot(o.lot.day, o.lot.opened_at, o.lot.closed_at, ln, an, ls, as_, o.lot.hand_sale))   # type: ignore[arg-type]
    return out


# ================================================================================================================ the judging rule
def holm_p(pvalues: Mapping[str, float | None], *, alpha: float, family: Sequence[str] = FAMILY) -> set[str]:
    """Holm over the whole family: a member with no p-value (``None`` or missing) counts at p = 1."""
    return ea.holm_reject({n: (1.0 if pvalues.get(n) is None else float(pvalues[n])) for n in family}, alpha=alpha)   # type: ignore[arg-type]


def judge(lots_by_name: Mapping[str, Sequence[ea.PairedLot]], *, clean_days: set[dt.date], first_day: dt.date | None = None,
          family: Sequence[str] = FAMILY) -> dict[str, ea.Judgement]:
    """The pre-registered read of this family (own count, K = len(family)): the same steps as ``evening_arms.judge_family`` with this module's constants.
    Lots opened before the LATER of ``first_day`` and ``FIRST_COUNTED_DAY`` never count; days outside ``clean_days`` are excluded and counted."""
    cutoff = max(first_day, FIRST_COUNTED_DAY) if first_day is not None else FIRST_COUNTED_DAY
    prepared: dict[str, tuple[list[ea.PairedLot], int]] = {}
    for name in family:
        eligible = [x for x in lots_by_name.get(name, ()) if x.day >= cutoff]
        excluded = len({x.day for x in eligible if x.day not in clean_days})
        prepared[name] = ([x for x in eligible if x.day in clean_days], excluded)
    stats: dict[str, dict[str, Any]] = {}
    p_help: dict[str, float | None] = {}
    p_hurt: dict[str, float | None] = {}
    for name, (lots, _) in prepared.items():
        wins = ea._windows(lots)
        n_win = len(wins)
        sessions = len({x.day for x in lots})
        read = 2 if n_win >= LOOKS[1] else 1 if n_win >= LOOKS[0] else None
        stats[name] = {"windows": n_win, "sessions": sessions, "read": read}
        if read is None:
            continue
        keep = LOOKS[read - 1]
        ordered = sorted(wins, key=lambda g: min(x.opened_at for x in g))[:keep]
        judged = [x for g in ordered for x in g]
        js = len({x.day for x in judged})
        if js < MIN_CLEAN_SESSIONS:
            stats[name].update(read=None, judged_sessions=js, judged_windows=keep)
            continue
        stats[name]["judged"] = judged
        mean, se, sess = ea._stats(ea._window_effects(judged, "next"))
        if mean is not None and se is not None and se > 0 and sess >= 2:
            t = mean / se
            stats[name].update(mean=mean, t=t)
            ph, pu = ea._t_sf(t, sess - 1), ea._t_sf(-t, sess - 1)
            if ph is not None and pu is not None:
                p_help[name], p_hurt[name] = ph, pu
                stats[name].update(p_help=ph, p_hurt=pu)
        elif mean is not None:
            stats[name].update(mean=mean)
    rej_help, rej_hurt = holm_p(p_help, alpha=ALPHA, family=family), holm_p(p_hurt, alpha=ALPHA, family=family)
    out: dict[str, ea.Judgement] = {}
    for name, (_, excluded) in prepared.items():
        s = stats[name]
        if s["read"] is None:
            if "judged_sessions" in s:
                note = (f"the first {s['judged_windows']} windows lie on only {s['judged_sessions']} clean session(s) ({s['windows']} window(s) and "
                        f"{s['sessions']} clean session(s) in all); a read needs those windows on {MIN_CLEAN_SESSIONS} sessions")
            else:
                note = f"{s['windows']} window(s) and {s['sessions']} clean session(s); a read needs {LOOKS[0]} windows and {MIN_CLEAN_SESSIONS} sessions"
            out[name] = ea.Judgement(name, "not read yet", s["windows"], s["sessions"], excluded, None, {}, note=note)
            continue
        verdict, conds = "no pass", {}
        for sign, rejected, word in ((1, rej_help, "helps"), (-1, rej_hurt, "hurts")):
            tried = ea._conditions(s["judged"], sign, name in rejected)
            if name in rejected and all(ok for ok, _ in tried.values()):
                verdict, conds = word, tried
                break
            if not conds:
                conds = tried if sign > 0 else conds
        if verdict == "no pass" and not conds:
            conds = ea._conditions(s["judged"], 1, False)
        out[name] = ea.Judgement(name, verdict, s["windows"], s["sessions"], excluded, s["read"], conds, mean=s.get("mean"), t=s.get("t"),
                                 p_help=s.get("p_help"), p_hurt=s.get("p_hurt"), holm_help=name in rej_help, holm_hurt=name in rej_hurt)
    return out


# ================================================================================================================ Part E: his custom sell price
def atr14(bars: Sequence[Bar]) -> float | None:
    """R-D's ``rd_lib.atr14`` at the newest bar: the mean true range of the last 14 bars of ONE continuous series (the first bar's true range is ``high - low``). Fewer than
    14 bars, or a non-finite value among the last 15, is unknown (``None``), never a short mean and never zero."""
    if len(bars) < 14:
        return None
    window = bars[-15:]
    if any(not all(isinstance(x, (int, float)) and math.isfinite(x) for x in (b.high, b.low, b.close)) for b in window):
        return None
    trs = []
    for i, b in enumerate(bars):
        if i == 0:
            trs.append(b.high - b.low)
        else:
            c = bars[i - 1].close
            trs.append(max(b.high - b.low, abs(b.high - c), abs(b.low - c)))
    return sum(trs[-14:]) / 14.0


def tercile(name: str, value: float | None) -> int | None:
    """0 (low), 1 (mid) or 2 (high) by the pinned cut points of ``name`` (``<=`` the first cut is low, ``<=`` the second mid); ``None`` for an unknown value."""
    if value is None or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    lo, hi = TP_CUTS[name]
    return 0 if value <= lo else 1 if value <= hi else 2


def check_target(t: float) -> float:
    """A target outside the setting's range would be read by the live reader as 0.15 without a word: it is refused here."""
    if isinstance(t, bool) or not isinstance(t, (int, float)) or not (TP_T_MIN <= t <= TP_T_MAX):
        raise ValueError(f"take-profit {t!r} is outside {TP_T_MIN} to {TP_T_MAX}: the live reader would silently read 0.15")
    return float(t)


def target_for(spec: TargetSpec, readings: Mapping[str, float | None]) -> tuple[float, bool]:
    """``(T, known)``: the target of ``spec`` for these readings and whether every reading it needs was known. An unknown reading sets the control's 15% and is counted."""
    if spec.measure == "FIXED":
        return float(spec.fixed), True            # type: ignore[arg-type]
    if spec.measure == "BOTH":
        a, b = tercile(f"HG{spec.k}", readings.get(f"HG{spec.k}")), tercile(f"RG{spec.k}", readings.get(f"RG{spec.k}"))
        if a is None or b is None:
            return CONTROL_T, False
        return (BOTH_HIGH_T if a == 2 and b == 2 else BOTH_LOW_T if a == 0 and b == 0 else CONTROL_T), True
    cell = tercile(f"{spec.measure}{spec.k}", readings.get(f"{spec.measure}{spec.k}"))
    if cell is None:
        return CONTROL_T, False
    return TP_MAPS[spec.map][cell], True          # type: ignore[index]


def buy_readings(finals: Sequence[FinalBar], prior: Sequence[Any], session_open: dt.datetime, session_close: dt.datetime, fill: dt.datetime, side: int,
                 ks: Sequence[int] = TIMEFRAMES) -> dict[str, float | None]:
    """HG_k, RG_k and HP_k on the newest k-bar the bot HAD at the buy (known by the fill). ATR14 runs over one continuous k-bar series: the last three usable prior sessions, then today."""
    prior = tuple(prior)
    out: dict[str, float | None] = {}
    today = session_open.astimezone(ET).date()
    earlier = sorted((s for s in prior if s.date < today), key=lambda s: s.date)[-3:]
    for k in ks:
        for name in (f"HG{k}", f"RG{k}", f"HP{k}"):
            out[name] = None
        series = HistSeries.build(finals, prior, session_open, session_close, k)
        j = int((fill - session_open).total_seconds() // 60) // k - 1
        while j >= 0:
            p = series.point(j)
            if p is not None and p.known_at <= fill:
                break
            j -= 1
        p = series.point(j) if j >= 0 else None
        if p is None or p.hist is None:
            continue
        if p.rsi is not None:
            out[f"RG{k}"] = side * (p.rsi - 50.0)
        if p.close is not None and p.close > 0:
            out[f"HP{k}"] = side * p.hist / p.close
        todays = _rule.tf_bars(bars_known_at(finals, p.known_at), session_open, session_close, k, p.bar_end)
        chain: list[Bar] = []
        for s in earlier:
            chain.extend(_rule.tf_bars(s.bars, s.session_open, s.session_close, k, None))
        atr = atr14(chain + todays)
        if atr is not None and atr > 0:
            out[f"HG{k}"] = side * p.hist / atr
    return out


@dataclass(frozen=True, slots=True)
class TargetOutcome:
    name: str
    t: float
    known: bool
    replay: ea.Replay | None
    complete: bool
    d_next: float
    d_same: float


def evaluate_target(lot: ea.ArmLot, spec: TargetSpec, readings: Mapping[str, float | None]) -> TargetOutcome:
    """Replay the lot with ONLY the take-profit changed (``overrides``): the stop, the floor and the same-day sale are the live ones. The live reader must read T back as T."""
    t, known = target_for(spec, readings)
    check_target(t)
    if lot.dials is not None and getattr(lot.dials, "values", None):
        from tbot.paper_trading.compute.long_term import profile_from_config

        if profile_from_config({**dict(lot.dials.values), TAKE_PROFIT_KEY: t}).take_profit_fraction != t:
            raise ValueError(f"the live reader did not read take-profit {t} back as {t}")
    live = ea.replay(lot)
    arm = live if t == CONTROL_T else ea.replay(lot, overrides={TAKE_PROFIT_KEY: t})
    ok = live.complete and arm.complete
    return TargetOutcome(spec.name, t, known, arm, ok, _delta(lot, live, arm, "next") if ok else 0.0, _delta(lot, live, arm, "same") if ok else 0.0)


@dataclass(frozen=True, slots=True)
class TargetLot:
    lot: ea.ArmLot
    outcomes: dict[str, TargetOutcome]
    judged: bool
    why: str | None


def paired_targets(tlots: Sequence[TargetLot], name: str) -> list[ea.PairedLot]:
    out = []
    for x in tlots:
        o = x.outcomes.get(name)
        if not x.judged or o is None or not o.complete or o.replay is None:
            continue
        live = ea.replay(x.lot)
        vals = (live.dollars(x.lot, "next"), o.replay.dollars(x.lot, "next"), live.dollars(x.lot, "same"), o.replay.dollars(x.lot, "same"))
        if None in vals:
            continue
        out.append(ea.PairedLot(x.lot.day, x.lot.opened_at, x.lot.closed_at, vals[0], vals[1], vals[2], vals[3], x.lot.hand_sale))   # type: ignore[arg-type]
    return out


# ---------------------------------------------------------------------------------------------------------- E3: what the spread cost on the real fills
def fill_given_up(rec: Mapping[str, Any]) -> dict[str, Any]:
    """What one paper fill gave up against the mid, and its concession against the touch. Unknown (``None``, with the reason) when the touch, the spread or the price is missing, or
    when the touch is not close to the fill (``touch_gap_s`` missing or beyond ``TOUCH_MAX_GAP_S``): never a zero.

    The mid is an ESTIMATE from two books: the touch (the recorded option book's ask for a buy, bid for a sell, at the fill) less or plus half of ``spread_at_fill`` (the spread of the book the
    decision was priced from). ``spread_at_fill`` is in premium units."""
    side = str(rec.get("side") or "").upper()
    price, touch, spread, qty = rec.get("price"), rec.get("touch_price"), rec.get("spread_at_fill"), rec.get("qty") or 1
    need = {"price": price, "touch_price": touch, "spread_at_fill": spread}
    missing = [n for n, v in need.items() if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v)]
    if side not in ("BUY", "SELL") or missing:
        return {"given_up_usd": None, "concession_usd": None, "why": "unknown: " + (", ".join(missing) if missing else f"side {side!r}") + " not recorded"}
    gap = rec.get("touch_gap_s")
    if not isinstance(gap, (int, float)) or isinstance(gap, bool) or not math.isfinite(gap):
        return {"given_up_usd": None, "concession_usd": None, "why": "unknown: the touch's distance from the fill (touch_gap_s) is not recorded"}
    if abs(gap) > TOUCH_MAX_GAP_S:
        return {"given_up_usd": None, "concession_usd": None, "why": f"unknown: the touch is {abs(gap):.0f} s from the fill (bound {TOUCH_MAX_GAP_S:.0f} s): not the touch of this fill"}
    half = spread / 2.0
    if side == "BUY":
        given, conc = (price - (touch - half)) * 100.0 * qty, (price - touch) * 100.0 * qty
    else:
        given, conc = ((touch + half) - price) * 100.0 * qty, (touch - price) * 100.0 * qty
    return {"given_up_usd": round(given, 2), "concession_usd": round(conc, 2), "why": None}


def _fill_day(f: Mapping[str, Any]) -> dt.date | None:
    d = f.get("day")
    if isinstance(d, dt.datetime):
        return d.astimezone(ET).date()
    if isinstance(d, dt.date):
        return d
    try:
        return dt.date.fromisoformat(str(d)) if d else None
    except ValueError:
        return None


def _fill_total(fills: Sequence[Mapping[str, Any]]) -> str:
    rows = [fill_given_up(f) for f in fills]
    known = [r["given_up_usd"] for r in rows if r["given_up_usd"] is not None]
    total = f"${sum(known):,.2f} given up against the mid on {len(known)} with a usable touch" if known else "no fill has a usable touch and a spread on record"
    return f"{len(rows)} fill(s): {total}; {len(rows) - len(known)} unknown (no touch record, or a touch too far from the fill)"


def fill_lines(fills: Sequence[Mapping[str, Any]], *, day: dt.date | None = None) -> list[str]:
    """The day file's fill-quality line (descriptive only; ``long_term`` fills only, which the loader guarantees): the day's fills and the running total since ``FIRST_COUNTED_DAY``.
    ``fills`` carries a ``day`` for each fill; with ``day`` None every fill is the day's."""
    head = ("Paper fills at the touch: this is what a fill at the touch gave up against the mid (an estimate from two books: the touch is the recorded option book's quote at the fill, "
            "the mid is the touch less (a buy) or plus (a sell) half of `spread_at_fill`, the decision book's spread), not a saving. Whether a mid limit would fill is not measured; this line changes no order and "
            "is never ranked.")
    since = f"since {FIRST_COUNTED_DAY:%a %d %b %Y}"
    every = [f for f in fills if (_fill_day(f) is None or _fill_day(f) >= FIRST_COUNTED_DAY)]
    todays = every if day is None else [f for f in every if _fill_day(f) == day]
    first = "No fill of a `long_term` lot is on record for this session (unknown, not zero)." if not todays else f"This session: {_fill_total(todays)}."
    return [head, first, f"Running total {since}: {_fill_total(every)}." if every else f"Running total {since}: no fill on record (unknown, not zero)."]


# ================================================================================================================ the bot's own log of the second price
@dataclass(frozen=True, slots=True)
class SpotLine:
    at: dt.datetime
    price: float


_SPOT = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) ET\s+INFO\s+spot: \S+ \$([0-9][0-9,]*\.?[0-9]*) \((?:uncorroborated, one source|agree to \$[0-9.]+)\)")


def parse_spot_lines(text: str) -> list[SpotLine]:
    """The bot's ``spot:`` log lines (the producer is ``RotatingSpot.describe``). A line in another shape is skipped, never read as a price."""
    out = []
    for line in str(text or "").splitlines():
        m = _SPOT.match(line.strip())
        if m:
            out.append(SpotLine(dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=ET), float(m.group(2).replace(",", ""))))
    return out


@dataclass(frozen=True, slots=True)
class Move:
    pct: float | None
    why: str | None


def overnight_move(spots: Sequence[SpotLine], *, prev_close_at: dt.datetime | None, prev_close: float | None, until: dt.datetime, max_age_s: float = 600.0,
                   coverage: str = "reaches") -> Move:
    """The move from yesterday's close to the last quote of the bot's own log within ``max_age_s`` before ``until`` (a quote after ``until`` is never read). With no quote the move is
    unknown, never zero, and the reason is the TRUE one: the log could not be read (``coverage`` ``unreadable``); the log read does not reach back that far (``cut``); the log
    reaches it and holds no ``spot:`` line there (``reaches``); and the bot's own gap, 20:00 to 04:00, only when ``until`` falls inside it (the bot asks the second price from 04:00 to 20:00)."""
    if prev_close is None or prev_close_at is None or not prev_close > 0:
        return Move(None, "not read: yesterday's close is not known")
    lo = until - dt.timedelta(seconds=max_age_s)
    near = [s for s in spots if lo <= s.at <= until]
    if near:
        return Move(100.0 * (near[-1].price / prev_close - 1.0), None)
    window = f"{max_age_s / 60:.0f} minutes before {until.astimezone(ET):%H:%M} ET"
    if coverage == "unreadable":
        return Move(None, f"not read: the bot's log could not be read, so the quote within {window} is unknown")
    if coverage == "cut":
        return Move(None, f"not read: the log that was read does not reach back to {lo.astimezone(ET):%H:%M} ET (it was cut or rotated), so the quote within {window} is unknown")
    local = until.astimezone(ET).time()
    if local >= dt.time(20, 0) or local < dt.time(4, 0):
        return Move(None, f"not read: the bot asks nothing from 20:00 to 04:00 and no quote of its own log lies within {window}")
    return Move(None, f"not read: the log was read back to {lo.astimezone(ET):%H:%M} ET and holds no `spot:` line within {window} (the quote was not asked or not logged)")


_LOG_STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) ET ", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class LogRead:
    text: str
    coverage: str            # "reaches" | "cut" | "unreadable"


def read_log_since(path: Any, *, since: dt.datetime, max_bytes: int = LOG_MAX_BYTES, chunk: int = 1_000_000) -> LogRead:
    """The bot's log from ``since`` to its end, read backwards in chunks until a dated line at or before ``since`` is in hand (read only; ``max_bytes`` caps the read).
    ``coverage``: ``reaches`` when such a line was found; ``cut`` when the file or the cap ended first; ``unreadable`` for a file that cannot be read."""

    def first_stamp(raw: bytes) -> dt.datetime | None:
        m = _LOG_STAMP.search(raw[:65536].decode("utf-8", "ignore"))
        return None if m is None else dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=ET)

    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            pos = size
            parts: list[bytes] = []
            head = b""
            while pos > 0 and size - pos < max_bytes:
                step = min(chunk, pos, max_bytes - (size - pos))
                pos -= step
                fh.seek(pos)
                piece = fh.read(step)
                parts.append(piece)
                head = piece + head[:65536]
                stamp = first_stamp(head)
                if stamp is not None and stamp <= since:
                    return LogRead(b"".join(reversed(parts)).decode("utf-8", "ignore"), "reaches")
            return LogRead(b"".join(reversed(parts)).decode("utf-8", "ignore"), "cut")
    except OSError:
        return LogRead("", "unreadable")


# ================================================================================================================ the day file
TITLE = "Practice exit: sell at the gap's maximum (watch only)"
LABEL = ("Hindsight on recorded fresh bids, one a cycle: a replay is not a fill model, and nothing here sells anything. Every lot is replayed by the live exit function; the practice "
         "adds ONE more exit (the first peak of the MACD gap, the earlier exit wins) and the table prints what it would have made beside what the live exit made. Practice dollars "
         "are never added to real dollars. A pass is a proposal for his word.")


@dataclass(frozen=True, slots=True)
class GapMaxReport:
    lines: tuple[str, ...]
    json: dict
    notes: tuple[str, ...] = field(default=())


def _money(v: float | None) -> str:
    return "n/a" if v is None else f"{'-' if v < 0 else '+'}${abs(v):,.2f}"


def _lot_json(o: PracticeLot) -> dict[str, Any]:
    return {"day": o.lot.day.isoformat(), "occ": o.lot.occ_symbol, "opened_at": o.lot.opened_at.isoformat(), "judged": o.judged, "left_out_why": o.left_out_why,
            "hand_sale": o.lot.hand_sale,
            "rungs": None if o.rungs is None else {n: {"fired": r.fired, "instants": [i.isoformat() for i in r.instants], "d_next": r.d_next, "d_same": r.d_same}
                                                    for n, r in o.rungs.items()}}


def _judgement_json(j: ea.Judgement) -> dict[str, Any]:
    return {"verdict": j.verdict, "read": j.read, "windows": j.windows, "sessions": j.sessions, "excluded_sessions": j.excluded_sessions, "mean": j.mean, "t": j.t,
            "p_help": j.p_help, "p_hurt": j.p_hurt, "holm_help": j.holm_help, "holm_hurt": j.holm_hurt, "note": j.note,
            "conditions": {k: {"ok": ok, "text": text} for k, (ok, text) in j.conditions.items()}}


def build_report(days: Mapping[dt.date, Sequence[PracticeLot]], *, clean_days: set[dt.date], first_day: dt.date | None = None, version_start: dt.date | None = None,
                 tp_version_start: dt.date | None = None, targets: Mapping[dt.date, Sequence[TargetLot]] | None = None, fills: Sequence[Mapping[str, Any]] | None = None,
                 context: Mapping[str, Any] | None = None, day: dt.date | None = None) -> GapMaxReport:
    """Section 5e of the day file and its JSON. The judged members are ``GM_ALL`` and ``GM_5`` (K = 2) and, as a second family with its own count, ``TG_HG5`` and ``TG_BOTH5``;
    everything else is descriptive and never ranked. A lot that could not be read says why and is never counted as 'no change'."""
    start = version_start or first_day
    every = [o for d in sorted(days) for o in days[d]]
    paired = {name: paired_lots(every, name) for name in RUNGS_NAMES}
    judging = judge({n: paired[n] for n in FAMILY}, clean_days=clean_days, first_day=start)
    t_every = [x for d in sorted(targets or {}) for x in (targets or {})[d]]
    tp_start = tp_version_start or start
    t_judging = judge({n: paired_targets(t_every, n) for n in TP_FAMILY}, clean_days=clean_days, first_day=tp_start, family=TP_FAMILY) if t_every or targets is not None else {}
    lines = [f"**{TITLE}.** Version {gm_version()}, tag {RULE_TAG}; counted from {max(start, FIRST_COUNTED_DAY) if start else FIRST_COUNTED_DAY:%a %d %b %Y}.", "", LABEL, "",
             f"Judged (K = {len(FAMILY)}): {', '.join(FAMILY)}. Descriptive, never ranked: {', '.join(DESCRIPTIVE)}.", ""]
    n_lots = len(every)
    n_judged = sum(1 for o in every if o.judged)
    lines.append(f"{n_lots} lot(s) read, {n_judged} judged, {n_lots - n_judged} not judged.")
    for o in every:
        if not o.judged:
            lines.append(f"- {o.lot.occ_symbol} {o.lot.opened_at.astimezone(ET):%a %H:%M}: not judged: {o.left_out_why}")
    lines += ["", "| Rung | Judged lots | Fired | Mean change, next fill | Mean change, deciding bid | Sum, next fill (practice dollars, apart from real) |", "|---|---|---|---|---|---|"]
    rung_json: dict[str, Any] = {}
    for spec in RUNGS:
        rows = [(o, o.rungs[spec.name]) for o in every if o.judged and o.rungs is not None]
        fired = [r for _, r in rows if r.fired]
        sn, ss = sum(r.d_next for _, r in rows), sum(r.d_same for _, r in rows)
        mean_n = None if not rows else sn / len(rows)
        mean_s = None if not rows else ss / len(rows)
        tag = "judged" if spec.judged else "descriptive"
        lines.append(f"| {spec.name} ({tag}) | {len(rows)} | {len(fired)} | {_money(mean_n)} | {_money(mean_s)} | {_money(sn if rows else None)} |")
        rung_json[spec.name] = {"judged": spec.judged, "lots": len(rows), "fired": len(fired), "sum_next": sn if rows else None, "sum_same": ss if rows else None}
    lines += ["", "**The judging read (own count, never pooled with the evening arms):**", *ea.render_judging_lines(judging)]
    if t_judging:
        lines += ["", f"**His custom sell price ({TP_TAG}, version {tp_version()}; own count, K = {len(TP_FAMILY)}; counted from {max(tp_start, FIRST_COUNTED_DAY) if tp_start else FIRST_COUNTED_DAY:%a %d %b %Y}):** "
                  "the take-profit target set at the buy from the size of the MACD gap; the stop, the floor and the same-day sale are the live ones.", *ea.render_judging_lines(t_judging)]
    lines += ["", *fill_lines(list(fills or []), day=day)]
    ctx = dict(context or {})
    if ctx:
        lines += ["", "Context (descriptive): " + "; ".join(f"{k}: {v}" for k, v in ctx.items())]
    js = {"version": gm_version(), "tag": RULE_TAG, "tp_version": tp_version(), "tp_tag": TP_TAG, "family": list(FAMILY), "descriptive": list(DESCRIPTIVE),
          "tp_family": list(TP_FAMILY), "first_counted_day": FIRST_COUNTED_DAY.isoformat(), "version_start": None if start is None else start.isoformat(),
          "tp_version_start": None if tp_start is None else tp_start.isoformat(),
          "judging": {n: _judgement_json(j) for n, j in judging.items()}, "tp_judging": {n: _judgement_json(j) for n, j in t_judging.items()},
          "rungs": rung_json, "lots": [_lot_json(o) for o in every],
          "targets": [{"day": x.lot.day.isoformat(), "occ": x.lot.occ_symbol, "judged": x.judged, "why": x.why,
                       "arms": {n: {"t": o.t, "known": o.known, "d_next": o.d_next, "d_same": o.d_same} for n, o in x.outcomes.items()}} for x in t_every],
          "fills": [dict(f, **fill_given_up(f)) for f in (fills or [])], "context": ctx}
    return GapMaxReport(tuple(lines), js)


RUNGS_NAMES = tuple(r.name for r in RUNGS)


# ================================================================================================================ read-only loaders (the review script hands them its own connection and folder)
def load_finals(data_dir: Any, last_day: dt.date, *, first_day: dt.date | None = None) -> dict[dt.date, tuple[FinalBar, ...]]:
    """Every one-minute bar version of the bot's own Webull record that was ever served final (``final_at`` set, the real-time tier), by Eastern day, for each session from
    ``first_day`` (default: ``FIRST_COUNTED_DAY``) through ``last_day``. Read only.

    Each session is read on its own (``sessions=1`` at the end of that day): the bar book's own look-back is a fixed number of sessions and calendar days, so a lot of 7 Dec would
    have lost its bars from about 5 Feb 2027 and been 'not judged' weeks before the first look. A delayed tier and a version that was never served final are never read."""
    from tbot.market_calendar import session_for
    from tbot.storage.bar_book import BarBook

    start = FIRST_COUNTED_DAY if first_day is None else first_day
    book = BarBook(data_dir)
    out: dict[dt.date, list[FinalBar]] = {}
    day = start
    while day <= last_day:
        if session_for(day) is not None:
            end = dt.datetime.combine(day, dt.time(23, 59), tzinfo=ET)
            for v in book.load_versions("TSLA", "webull", as_of=end, sessions=1):
                if v.final_at is None or v.delay_minutes != 0:
                    continue
                out.setdefault(v.bar.ts.astimezone(ET).date(), []).append(FinalBar(v.bar, v.final_at, v.first_seen))
        day += dt.timedelta(days=1)
    return {d: tuple(v) for d, v in out.items()}


def load_prior(data_dir: Any, day: dt.date, session_open: dt.datetime) -> tuple[Any, ...]:
    """The prior sessions as the gate had them at the open of ``day`` (the gate's recipe: the union of the usable and the first-20 sets, as of the open)."""
    from tbot.market_calendar import session_for
    from tbot.paper_trading.data.multi_tf_inputs import PriorSessionLoader
    from tbot.storage.bar_book import BarBook

    found = PriorSessionLoader(BarBook(data_dir)).prior_sessions(session_open, as_of=session_open)
    union: dict[dt.date, Any] = {}
    for rec in (*found.usable, *found.first20):
        union.setdefault(rec.day, rec)
    built = []
    for d in sorted(union):
        s = session_for(d)
        if s is not None:
            built.append(_rule.SessionBars(s.open, s.close, union[d].bars))
    return tuple(built)


def load_entry_rules(conn: Any, day: dt.date) -> dict[str, dict[str, Any]]:
    """``{order id: meta.long_term.rule}`` of the ``long_term`` ENTRY orders of the Eastern ``day`` (SELECT only; the newest event of an order that carried a rule)."""
    lo = (dt.datetime.combine(day, dt.time(0, 0), tzinfo=ET) - dt.timedelta(days=1)).astimezone(dt.UTC).isoformat()
    hi = dt.datetime.combine(day + dt.timedelta(days=2), dt.time(0, 0), tzinfo=ET).astimezone(dt.UTC).isoformat()
    out: dict[str, dict[str, Any]] = {}
    for row in conn.execute("SELECT order_id, payload_json, venue FROM order_events WHERE recorded_at >= ? AND recorded_at < ? ORDER BY event_id", (lo, hi)):
        if row["venue"] != "webull":
            continue
        try:
            meta = (json.loads(row["payload_json"]) or {}).get("meta") or {}
        except (TypeError, ValueError, AttributeError):
            continue
        detail = meta.get("long_term") if isinstance(meta, dict) else None
        if not isinstance(meta, dict) or meta.get("exit") or meta.get("strategy") != "long_term" or not isinstance(detail, dict):
            continue
        if isinstance(detail.get("rule"), dict):
            out[str(row["order_id"])] = detail["rule"]
    return out


def load_fills(conn: Any, day: dt.date) -> list[dict[str, Any]]:
    """The fills of the ``long_term`` lots on the Webull venue on the Eastern ``day``, with the touch and the spread the ledger recorded (SELECT only, through the ledger's own
    ``long_term_fills`` view: a fill of another strategy is not in it). An ESTIMATED spread is read as unknown. Each record carries the touch's provenance (``touch_gap_s``,
    ``touch_source``) and its ``day``."""
    out = []
    for row in conn.execute("SELECT order_id, qty, price, spread_at_fill, spread_estimated, touch_price, touch_gap_s, touch_source, limit_price, filled_at "
                            "FROM long_term_fills WHERE venue = 'webull' ORDER BY fill_id"):
        try:
            at = dt.datetime.fromisoformat(str(row["filled_at"]))
        except ValueError:
            continue
        if at.tzinfo is None or at.astimezone(ET).date() != day or not row["qty"]:
            continue
        out.append({"order_id": str(row["order_id"]), "day": day, "side": "BUY" if row["qty"] > 0 else "SELL", "qty": abs(int(row["qty"])), "price": row["price"],
                    "spread_at_fill": None if row["spread_estimated"] else row["spread_at_fill"], "touch_price": row["touch_price"], "touch_gap_s": row["touch_gap_s"],
                    "touch_source": row["touch_source"], "limit_price": row["limit_price"]})
    return out


def group_by_opening_day(arm_lots: Mapping[dt.date, Sequence[tuple[ea.ArmLot, str | None]]], *, first_day: dt.date | None = None
                         ) -> dict[dt.date, list[tuple[ea.ArmLot, str | None]]]:
    """``arm_lots`` is keyed by the day a lot CLOSED; a lot is read on the bars and the parity of the day it was OPENED (its Eastern date). A lot opened before ``first_day``
    (default ``FIRST_COUNTED_DAY``) is history and is left out."""
    floor = FIRST_COUNTED_DAY if first_day is None else first_day
    out: dict[dt.date, list[tuple[ea.ArmLot, str | None]]] = {}
    for closed in sorted(arm_lots):
        for lot, order_id in arm_lots[closed]:
            opened = lot.opened_at.astimezone(ET).date()
            if opened >= floor:
                out.setdefault(opened, []).append((lot, order_id))
    return {d: out[d] for d in sorted(out)}


def evaluate_day(lots: Sequence[tuple[ea.ArmLot, str | None]], finals: Sequence[FinalBar], prior: Sequence[Any], session_open: dt.datetime, session_close: dt.datetime,
                 rules: Mapping[str, Mapping[str, Any]]) -> tuple[list[PracticeLot], list[TargetLot]]:
    """One session: the practice replay and the target arms of every lot, sharing one series for each timeframe."""
    prior = tuple(prior)
    series = {k: HistSeries.build(finals, prior, session_open, session_close, k) for k in TIMEFRAMES} if finals else {}
    coverage_end = max((f.bar.ts for f in finals), default=None)
    if coverage_end is not None:
        coverage_end += dt.timedelta(minutes=1)                       # the end of the newest bar the bot recorded
    practice: list[PracticeLot] = []
    tlots: list[TargetLot] = []
    for lot, order_id in lots:
        rec = rules.get(order_id) if order_id else None
        out = evaluate_lot(lot, series, rec, coverage_end=coverage_end, session_close=session_close)
        practice.append(out)
        side = out.side
        if side is None or not out.judged:
            tlots.append(TargetLot(lot, {}, False, out.left_out_why))
            continue
        readings = buy_readings(finals, prior, session_open, session_close, lot.opened_at, side)
        tlots.append(TargetLot(lot, {s.name: evaluate_target(lot, s, readings) for s in TP_TARGETS}, True, None))
    return practice, tlots
