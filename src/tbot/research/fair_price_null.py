"""A fair-price benchmark for the daily report: what a paper lot is worth against a null (F12, 24 Nov 2026). MODELLED.

THE MISTAKE. The daily review judged a day against zero. A ``long_term`` lot pays the spread and a fee before the stock moves,
so the fair expectation of the rule is NOT zero. R3 measured it with a model on the first 19 lots: about -$16 to -$25 a lot for the
+15% / -20% / 15:40 rule (central and worst single variant here), -$21 to -$30 in R3. A day of -$98 (19 Nov) looks bad against zero
and is close to its null; a day of +$769 (20 Nov) looks like skill and sits about $900 above the null on a +2.6% trend day. Without
the null the report cannot say which.

**What this module is.** Pure: no I/O, no clock, no random numbers. A lot's null is the expected net of ONE rule on a
fairly priced option: the real contract, the entry state of the book (spot, mid, spread), a driftless stock, Black-Scholes at the
implied volatility of the entry mid, the +target / -stop test on the BID every minute, and the same-day sale at the flatten time.
It is a model: not a fill, not a forecast, not a measurement.

**Why a grid and not a Monte Carlo.** R3 used ``numpy.random.default_rng``. A fixed seed gives the same numbers only for the same
numpy version, and a review that prints another cent after a package update is not deterministic. Here the log-price is a Markov
chain on a grid: each minute the mass is convolved with the normal law of the one-minute log return (cell probabilities from
``ndtr``), the bid is priced on the grid, and the mass at or above the target or at or below the stop leaves at that minute's bid
(the target is tested first, as R3 does). Because a call's bid rises and a put's falls with the stock, the bid test is a test on the
stock, minute by minute. On R3's 19 lots the grid sums to -$393.4 against R3's -$397.1; the largest difference of one lot is $1.77
(R3's own standard error is about $0.3 at 20,000 paths); a refinement of the step from 0.35 to 0.18 moves a lot by under $0.25. The
same input always gives the same cents.

**The four choices that move the number.** All four are printed as a RANGE, never one point (``VARIANTS``): the implied volatility is
solved from the entry mid (not the vendor's); the exit slip under the bid is 0.00 centrally (the ledger's sells filled at the printed
bid: mean +$0.007) and R3's $0.05 is in the range; time decays in calendar time centrally (``years_to_expiry``) and a full calendar
day charged inside the 390 trading minutes is in the range; the exit spread equals the entry spread centrally and 1.7 times it is in
the range. The fees are the lot's own recorded fees, both legs, so the null and the recorded net are both AFTER fees.

**The break-even drift** is the drift in the lot's favour (percent of spot, spread evenly over the hold, to the flatten time) at
which the expected net is zero: a secant from 0.0 and 0.6, at most four more steps, stop at |EV| under $0.05, with a bisection on
[-3%, +6%] when the secant does not settle. A negative answer is possible and is printed; it is never clipped at zero. When no root
lies in [-3%, +6%] it says "not found". **The realised drift** is hindsight: the move of TSLA in the lot's favour from the final
1-minute bar closes only (one source), to the flatten time and to the actual sale.

Not claimed: that the null is the market's fair price (Black-Scholes, flat IV, one spread, calendar-time decay); that a day above it
shows skill (a day is one window, and the sentence always says "insufficient" under 30); that the expected net of the rule is
negative in general; that the break-even predicts anything. A model is not a measurement. Review script only: nothing here is loaded by
the bot (``tests/test_fair_price_null.py`` runs a fresh interpreter that imports ``tbot.app``).
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy.special import ndtr

from tbot.compute.greeks import DEFAULT_RATE, implied_vol
from tbot.compute.timeto import years_to_expiry
from tbot.data.chain import parse_occ_symbol

__all__ = [
    "VARIANTS",
    "EntryRow",
    "FairPriceDay",
    "LotInput",
    "LotResult",
    "breakeven_drift",
    "build_day",
    "compute_lot",
    "entry_state",
    "realised_drift",
    "render_lines",
    "to_json",
    "trend_lines",
]

TRADING_DAYS = 252
MINUTES_PER_DAY = 390
GRID_STEP = 0.35
"""The grid step in one-minute standard deviations. Pinned: within $0.25 a lot of step 0.18 (a test)."""
GRID_SPAN = 6.5
"""How far the grid reaches, in standard deviations of the whole walk."""
KERNEL_SD = 6.0
"""How far the one-minute kernel reaches, in standard deviations (18 steps at 0.35)."""
FRESH_ENTRY_S = 30.0
"""An entry row whose quote was older than this at the snapshot (or whose ``carried`` flag is not recorded) is said in the day's text."""
ENTRY_MAX_AGE_S = 120.0
"""A book row older than this before the fill is no entry state: unknown, said with its age (a judgement; R3 saw 10 to 20 s)."""
BREAKEVEN_RANGE = (-3.0, 6.0)
"""The break-even drift is looked for between these percents of spot; outside it the line says "not found"."""
BREAKEVEN_TOLERANCE_USD = 0.05
MAX_BAR_LAG = dt.timedelta(minutes=3)
"""A realised drift needs a final bar that ended within this long of the instant it is measured to."""
EDGE = 1e-9
"""The tolerance of the target and stop tests on the bid (as ``long_term_exits`` and R3)."""
MIN_WINDOWS = 30

# (name, exit slip under the bid in dollars, time convention, exit spread multiple). The first is central.
VARIANTS: tuple[tuple[str, float, str, float], ...] = (
    ("central", 0.0, "A", 1.0),
    ("slip 0.05", 0.05, "A", 1.0),
    ("time in trading days", 0.0, "B", 1.0),
    ("exit spread 1.7x", 0.0, "A", 1.7),
)


# ------------------------------------------------------------------------------------------------ inputs and outputs
@dataclass(frozen=True, slots=True)
class EntryRow:
    """One row of the recorded option book for the lot's contract, as the loader gives it."""

    snapshot_ts: dt.datetime
    bid: float | None
    ask: float | None
    spot: float | None
    quote_age_s: float | None
    carried: bool | None
    source: str | None = "webull"


@dataclass(frozen=True, slots=True)
class LotInput:
    """One closed paper lot, with the facts the null needs. ``entry`` is ``None`` when no usable book row exists, and then
    ``entry_why`` says why."""

    occ_symbol: str
    quantity: int
    filled_at: dt.datetime
    sold_at: dt.datetime | None
    paid: float
    fees: float | None
    recorded_net: float | None
    exit_reason: str | None
    entry: EntryRow | None = None
    entry_why: str | None = None


@dataclass(frozen=True, slots=True)
class LotResult:
    occ_symbol: str
    side: str
    paid: float
    exit_reason: str | None
    hand_sale: bool
    recorded_net: float | None
    known: bool
    why: str | None = None
    iv: float | None = None
    central: float | None = None
    low: float | None = None
    high: float | None = None
    variants: Mapping[str, float] = field(default_factory=dict)
    p_target: float | None = None
    p_stop: float | None = None
    p_flatten: float | None = None
    breakeven_pct: float | None = None
    breakeven_usd: float | None = None
    breakeven_why: str | None = None
    realised_flatten_pct: float | None = None
    realised_sale_pct: float | None = None
    mass: float | None = None
    entry_quote_age_s: float | None = None
    entry_carried: bool | None = None
    """What the entry row said about itself: the age of its quote at the snapshot, and its ``carried`` flag (``None``: not recorded)."""

    @property
    def recorded_minus_null(self) -> float | None:
        if not self.known or self.central is None or self.recorded_net is None:
            return None
        return round(self.recorded_net - self.central, 2)


@dataclass(frozen=True, slots=True)
class FairPriceDay:
    day: dt.date
    lots: tuple[LotResult, ...]
    stop: float
    target: float
    flatten_note: str | None = None
    notes: tuple[str, ...] = ()
    trend: tuple[str, ...] = ()

    @property
    def counted(self) -> tuple[LotResult, ...]:
        """The lots that have a null AND a recorded net: the only ones in either sum."""
        return tuple(r for r in self.lots if r.known and r.central is not None and r.recorded_net is not None)

    @property
    def recorded_sum(self) -> float:
        return round(sum(r.recorded_net or 0.0 for r in self.counted), 2)

    @property
    def null_sum(self) -> float:
        return round(sum(r.central or 0.0 for r in self.counted), 2)

    @property
    def difference(self) -> float:
        return round(self.recorded_sum - self.null_sum, 2)

    @property
    def variant_sums(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for name, *_rest in VARIANTS:
            out[name] = round(sum(r.variants.get(name, 0.0) for r in self.counted), 2)
        return out

    @property
    def range(self) -> tuple[float, float]:
        sums = list(self.variant_sums.values()) or [0.0]
        return min(sums), max(sums)


# ------------------------------------------------------------------------------------------------ the model
def _sign(right: str) -> int:
    return 1 if right == "C" else -1


def _bs_vec(s: np.ndarray, k: float, t: float, sigma: float, right: str, r: float) -> np.ndarray:
    t = max(t, 1e-6)
    sd = sigma * math.sqrt(t)
    d1 = (np.log(s / k) + (r + 0.5 * sigma * sigma) * t) / sd
    d2 = d1 - sd
    disc = math.exp(-r * t)
    if right == "C":
        return s * ndtr(d1) - k * disc * ndtr(d2)
    return k * disc * ndtr(-d2) - s * ndtr(-d1)


def _walk(*, s0: float, k: float, right: str, iv: float, t0: float, nmin: int, paid: float, half: float,
          target: float | None, stop: float | None, convention: str, drift_pct: float, r: float = DEFAULT_RATE,
          step: float = GRID_STEP, span: float = GRID_SPAN) -> dict[str, float]:
    """One walk on the grid. Returns ``mean_bid`` (the expected bid at which the lot leaves, before any slip), ``p_target``,
    ``p_stop``, ``p_flatten`` and ``mass`` (the total probability accounted for, 1 within the grid's edge leakage).

    Each minute the mass is convolved with the one-minute kernel, the bid is ``max(Black-Scholes - half spread, 0)`` on the grid,
    the mass at or above ``paid * (1 + target)`` leaves first, then the mass at or below ``paid * (1 - stop)``; at the last minute
    everything left leaves at that minute's bid. ``target`` or ``stop`` of ``None`` is no barrier (the closed-form test)."""
    sigma = iv / math.sqrt(TRADING_DAYS * MINUTES_PER_DAY)
    h = sigma * step
    reach = math.ceil(span * math.sqrt(nmin) / step)
    half_kernel = math.ceil(KERNEL_SD / step)
    x = np.arange(-reach, reach + 1) * h
    spots = s0 * np.exp(x)
    favour = math.log(1.0 + _sign(right) * drift_pct / 100.0)
    mean = r / (TRADING_DAYS * MINUTES_PER_DAY) + favour / nmin - 0.5 * sigma * sigma
    j = np.arange(-half_kernel, half_kernel + 1)
    kernel = ndtr(((j + 0.5) * h - mean) / sigma) - ndtr(((j - 0.5) * h - mean) / sigma)
    kernel = kernel / kernel.sum()
    mass = np.zeros(2 * reach + 1)
    mass[reach] = 1.0
    up = None if target is None else paid * (1.0 + target) - EDGE
    down = None if stop is None else paid * (1.0 - stop) + EDGE
    total_bid = p_target = p_stop = gone = 0.0
    for minute in range(1, nmin + 1):
        mass = np.convolve(mass, kernel, mode="same")
        if convention == "B":
            t = t0 - (minute / MINUTES_PER_DAY) / 365.0
        else:
            t = t0 - (minute * 60.0) / (365.0 * 86400.0)
        bid = np.maximum(_bs_vec(spots, k, t, iv, right, r) - half, 0.0)
        hit_up = (bid >= up) if up is not None else np.zeros(bid.shape, bool)
        hit_down = ((bid <= down) & ~hit_up) if down is not None else np.zeros(bid.shape, bool)
        if minute < nmin:
            leaving = hit_up | hit_down
            total_bid += float((mass[leaving] * bid[leaving]).sum())
            p_target += float(mass[hit_up].sum())
            p_stop += float(mass[hit_down].sum())
            gone += float(mass[leaving].sum())
            mass = np.where(leaving, 0.0, mass)
        else:
            p_target += float(mass[hit_up].sum())
            p_stop += float(mass[hit_down].sum())
            total_bid += float((mass * bid).sum())
            gone += float(mass.sum())
    mean_bid = total_bid / gone if gone > 0 else 0.0
    return {"mean_bid": mean_bid, "p_target": p_target, "p_stop": p_stop,
            "p_flatten": max(0.0, gone - p_target - p_stop), "mass": gone}


def _expected_exit_bid(*, s0: float, k: float, right: str, iv: float, t0: float, nmin: int, half: float = 0.0,
                      convention: str = "A", r: float = DEFAULT_RATE, step: float = GRID_STEP) -> tuple[float, float]:
    """``(expected bid at the flatten, mass)`` with NO barrier: the closed-form test of the grid (a test compares it with an
    independent Gauss-Hermite integral of the same Black-Scholes price)."""
    out = _walk(s0=s0, k=k, right=right, iv=iv, t0=t0, nmin=nmin, paid=1.0, half=half, target=None, stop=None,
                convention=convention, drift_pct=0.0, r=r, step=step)
    return out["mean_bid"], out["mass"]


def _ev(inp: Mapping[str, Any], *, slip: float, convention: str, spread: float, drift_pct: float = 0.0,
        step: float = GRID_STEP) -> dict[str, float]:
    walk = _walk(s0=inp["s0"], k=inp["k"], right=inp["right"], iv=inp["iv"], t0=inp["t0"], nmin=inp["nmin"], paid=inp["paid"],
                 half=inp["half"] * spread, target=inp["target"], stop=inp["stop"], convention=convention, drift_pct=drift_pct,
                 step=step)
    ev = (walk["mean_bid"] - slip - inp["paid"]) * 100.0 * inp["qty"] - inp["fees"]
    return {**walk, "ev": ev}


def breakeven_drift(inp: Mapping[str, Any]) -> tuple[float | None, str | None]:
    """The drift in the lot's favour (percent of spot) at which the central expected net is zero, or ``(None, why)``.
    Never clipped: a negative answer means the null is positive for this lot."""
    def f(d: float) -> float:
        return _ev(inp, slip=0.0, convention="A", spread=1.0, drift_pct=d)["ev"]

    lo, hi = BREAKEVEN_RANGE
    d0, d1 = 0.0, 0.6
    f0, f1 = f(d0), f(d1)
    if abs(f0) < BREAKEVEN_TOLERANCE_USD:
        return d0, None
    for step in range(5):                         # four secant steps; the fifth pass only looks at the last one
        if abs(f1) < BREAKEVEN_TOLERANCE_USD:
            return d1, None
        if step == 4 or f1 == f0:
            break
        d2 = d1 - f1 * (d1 - d0) / (f1 - f0)
        if not math.isfinite(d2) or not lo <= d2 <= hi:
            break
        d0, f0, d1 = d1, f1, d2
        f1 = f(d1)
    f_lo, f_hi = f(lo), f(hi)
    if f_lo == 0.0:
        return lo, None
    if f_lo * f_hi > 0.0:
        return None, f"not found: the expected net does not cross zero between {lo:+.0f}% and {hi:+.0f}% of spot"
    a, b = lo, hi
    for _ in range(40):
        mid = (a + b) / 2.0
        if f(mid) * f_lo > 0.0:
            a = mid
        else:
            b = mid
    return (a + b) / 2.0, None


# ------------------------------------------------------------------------------------------------ the entry state
def entry_state(rows: Sequence[EntryRow], filled_at: dt.datetime, *, max_age_s: float = ENTRY_MAX_AGE_S
                ) -> tuple[EntryRow | None, str | None]:
    """The book row the lot entered on, or ``(None, why)``. The LAST row at or before the fill that is usable: from the Webull
    book (the series the bot trades on: the source reads ``webull_chain`` in the recorded book), not carried (``carried`` True is a
    copy of an older read; ``None`` is a book written before the flag existed and is USED, and said: the brief's rule is "not
    carried", and 19 and 20 Nov hold the flag on 7 of 374 rows), with a measured quote age, two-sided and with a spot. A row after the fill is never used. A newest usable row older than ``max_age_s`` before the fill is no entry
    state, and the reason names its age (unknown is not zero)."""
    if filled_at.tzinfo is None:
        return None, "the fill has no timezone-aware time"
    usable: list[EntryRow] = []
    seen_before = 0
    for row in rows:
        if row.snapshot_ts.tzinfo is None or row.snapshot_ts > filled_at:
            continue
        seen_before += 1
        if (row.source is not None and not str(row.source).startswith("webull")) or row.carried is True:
            continue
        age = row.quote_age_s
        if age is None or not math.isfinite(age) or age < 0:
            continue
        if not (_pos(row.bid) and _pos(row.ask) and row.ask >= row.bid and _pos(row.spot)):    # type: ignore[operator]
            continue
        usable.append(row)
    if not usable:
        why = ("no book row of this contract at or before the fill" if not seen_before else
               "no usable book row at or before the fill (every one carried, without a measured age, one-sided or from another source)")
        return None, why
    newest = max(usable, key=lambda r: r.snapshot_ts)
    lag = (filled_at - newest.snapshot_ts).total_seconds()
    if lag > max_age_s:
        minutes = lag / 60.0
        return None, f"no entry state (the newest usable book row is {minutes:.0f} min old at the fill, over {max_age_s:.0f} s)"
    return newest, None


def _pos(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value) and value > 0


# ------------------------------------------------------------------------------------------------ realised drift
def realised_drift(closes: Sequence[tuple[dt.datetime, float]], *, side: int, entered_at: dt.datetime, until: dt.datetime | None
                   ) -> float | None:
    """The move of the stock in the lot's favour, in percent, from the close of the last FINAL 1-minute bar that ended at or before
    ``entered_at`` to the close of the last one that ended at or before ``until``. ``side`` is +1 for a call and -1 for a put
    (a put gains when the stock falls). ``None`` (unknown, not zero) when a bar is missing or older than :data:`MAX_BAR_LAG`.
    Hindsight, from bars only: the model's spot is never mixed in."""
    if until is None or entered_at.tzinfo is None or until.tzinfo is None:
        return None
    minute = dt.timedelta(minutes=1)

    def at(when: dt.datetime) -> float | None:
        best: tuple[dt.datetime, float] | None = None
        for ts, close in closes:
            if ts.tzinfo is None or ts + minute > when:
                continue
            if best is None or ts > best[0]:
                best = (ts, close)
        if best is None or when - (best[0] + minute) > MAX_BAR_LAG or not _pos(best[1]):
            return None
        return best[1]

    start, end = at(entered_at), at(until)
    if start is None or end is None:
        return None
    return side * (end / start - 1.0) * 100.0


# ------------------------------------------------------------------------------------------------ one lot, one day
def compute_lot(lot: LotInput, *, target: float, stop: float, flatten_at: dt.datetime,
                closes: Sequence[tuple[dt.datetime, float]] = (), step: float = GRID_STEP) -> LotResult:
    """The null of one lot. Never raises: a lot it cannot model is an unknown result with the reason."""
    try:
        _root, expiry, right, strike = parse_occ_symbol(lot.occ_symbol)
        right, strike = str(right).upper(), float(strike)
    except Exception:
        return LotResult(lot.occ_symbol, "?", lot.paid, lot.exit_reason, False, lot.recorded_net, False,
                         "the contract symbol could not be read")
    side = "call" if right == "C" else "put"
    base = dict(occ_symbol=lot.occ_symbol, side=side, paid=lot.paid, exit_reason=lot.exit_reason,
                hand_sale=str(lot.exit_reason or "") == "operator_manual", recorded_net=lot.recorded_net)

    def unknown(why: str) -> LotResult:
        return LotResult(known=False, why=why, **base)

    if lot.entry is None:
        return unknown(lot.entry_why or "no entry state")
    if lot.fees is None or not math.isfinite(lot.fees):
        return unknown("the lot's fees are not recorded")
    if not _pos(lot.paid) or lot.quantity <= 0:
        return unknown("the price paid or the quantity is not usable")
    if lot.filled_at.tzinfo is None or flatten_at.tzinfo is None:
        return unknown("a time has no timezone")
    nmin = int((flatten_at - lot.filled_at).total_seconds() // 60)
    if nmin < 1:
        return unknown("the fill is at or after the flatten time")
    entry = lot.entry
    assert entry.bid is not None and entry.ask is not None and entry.spot is not None
    mid = (entry.bid + entry.ask) / 2.0
    t_snapshot = years_to_expiry(entry.snapshot_ts, expiry)
    iv = implied_vol(mid, entry.spot, strike, t_snapshot, right)
    if iv is None or not math.isfinite(iv) or iv <= 0:
        return unknown("the entry mid has no implied volatility (outside the no-arbitrage bounds)")
    inp = dict(s0=entry.spot, k=strike, right=right, iv=iv, t0=years_to_expiry(lot.filled_at, expiry), nmin=nmin, paid=lot.paid,
               half=(entry.ask - entry.bid) / 2.0, target=target, stop=stop, qty=lot.quantity, fees=float(lot.fees))
    variants: dict[str, float] = {}
    central: dict[str, float] = {}
    for name, slip, convention, spread in VARIANTS:
        out = _ev(inp, slip=slip, convention=convention, spread=spread, step=step)
        variants[name] = round(out["ev"], 2)
        if name == "central":
            central = out
    be, be_why = breakeven_drift(inp)
    sign = _sign(right)
    drift_flat = realised_drift(closes, side=sign, entered_at=lot.filled_at, until=flatten_at)
    drift_sale = realised_drift(closes, side=sign, entered_at=lot.filled_at, until=lot.sold_at)
    return LotResult(known=True, iv=iv, central=variants["central"], low=min(variants.values()), high=max(variants.values()),
                     variants=variants, p_target=central["p_target"], p_stop=central["p_stop"], p_flatten=central["p_flatten"],
                     breakeven_pct=be, breakeven_usd=None if be is None else round(be / 100.0 * entry.spot, 2),
                     breakeven_why=be_why, realised_flatten_pct=drift_flat, realised_sale_pct=drift_sale,
                     mass=central["mass"], entry_quote_age_s=entry.quote_age_s, entry_carried=entry.carried, **base)


def build_day(day: dt.date, lots: Sequence[LotInput], *, target: float, stop: float, flatten_at: dt.datetime,
              closes: Sequence[tuple[dt.datetime, float]] = (), flatten_note: str | None = None,
              notes: Sequence[str] = ()) -> FairPriceDay:
    """The day's lots, each modelled. A lot's failure is its own: it never stops the others."""
    results: list[LotResult] = []
    for lot in sorted(lots, key=lambda x: (x.filled_at, x.occ_symbol)):
        try:
            results.append(compute_lot(lot, target=target, stop=stop, flatten_at=flatten_at, closes=closes))
        except Exception as exc:                          # a model that fails is unknown, never a zero
            results.append(LotResult(lot.occ_symbol, "?", lot.paid, lot.exit_reason, False, lot.recorded_net, False,
                                     f"the null could not be computed ({type(exc).__name__})"))
    return FairPriceDay(day, tuple(results), stop, target, flatten_note, tuple(notes))


# ------------------------------------------------------------------------------------------------ the trend
def trend_lines(day: dt.date, records: Mapping[dt.date, Mapping[str, Any] | None], first: dt.date) -> tuple[str, ...]:
    """"Since <first>": recorded minus null per earlier day, from the day files already written (their ``fair_price`` key; no
    recomputation, no book read). A day file without the key reads "no record". ``records`` maps a date to its JSON dict, or
    ``None`` for a day with no file. The sum counts only days that have a record."""
    lines: list[str] = []
    rec_total = null_total = 0.0
    counted = 0
    for d in sorted(k for k in records if first <= k < day):
        entry = records[d]
        fair = entry.get("fair_price") if isinstance(entry, Mapping) else None
        if not isinstance(fair, Mapping) or not isinstance(fair.get("day"), Mapping):
            lines.append(f"{d:%a %d %b}: no record")
            continue
        summary = fair["day"]
        rec, nul = summary.get("recorded_sum"), summary.get("null_sum")
        if not isinstance(rec, int | float) or not isinstance(nul, int | float):
            lines.append(f"{d:%a %d %b}: no record")
            continue
        counted += 1
        rec_total += rec
        null_total += nul
        lines.append(f"{d:%a %d %b}: recorded {_money(rec)} (after fees), modelled null {_money(nul)}, recorded minus null "
                     f"{_money(rec - nul)}")
    if counted:
        lines.append(f"sum over {counted} day(s) with a record: recorded {_money(rec_total)}, modelled null {_money(null_total)}, "
                     f"recorded minus null {_money(rec_total - null_total)}")
    return tuple(lines)


# ------------------------------------------------------------------------------------------------ text
def _money(value: float) -> str:
    return f"{'-' if value < 0 else '+'}${abs(value):,.2f}"


def _pct(value: float | None) -> str:
    return "unknown" if value is None else f"{value:+.2f}%"


def _lot_row(r: LotResult) -> str:
    sold = "by hand" if r.hand_sale else (r.exit_reason or "unknown")
    rec = "not recorded" if r.recorded_net is None else _money(r.recorded_net)
    head = f"| modelled | `{r.occ_symbol}` | {r.side} | {r.paid:.2f} | {rec} | {sold} |"
    if not r.known or r.central is None or r.low is None or r.high is None:
        return f"{head} no null: {r.why} | | | | |"
    be = r.breakeven_why if r.breakeven_pct is None else f"{_pct(r.breakeven_pct)} ({_money(r.breakeven_usd or 0.0)})"
    gap = "recorded net not known" if r.recorded_minus_null is None else _money(r.recorded_minus_null)
    return (f"{head} {_money(r.central)} ({_money(r.low)} to {_money(r.high)}) | "
            f"{(r.p_target or 0.0):.0%} / {(r.p_stop or 0.0):.0%} / {(r.p_flatten or 0.0):.0%} | {be} | "
            f"{_pct(r.realised_flatten_pct)} / {_pct(r.realised_sale_pct)} | {gap} |")


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def render_lines(day: FairPriceDay) -> list[str]:
    """The lines of section 1d. Every lot row starts with the word "modelled"; the null is never added to a recorded figure and
    never shares a column with one."""
    out = ["Modelled, not recorded: a fair-price null is the expected net of this rule on a fairly priced option (Black-Scholes at the "
           "implied volatility of the entry mid, a driftless stock, the lot's own entry spread and fees, the target and the stop tested "
           "on the bid every minute, the same-day sale at the flatten time). It is not a fill and not a forecast. The recorded net is "
           "AFTER fees; so is the null."]
    out.append(f"The rule modelled: target +{day.target:.0%}, stop -{day.stop:.0%} (the settings read when this record was written; a "
               "later run of an earlier day reads the settings then in force, not the stop the lot ran under). The range is the "
               "lowest and highest of four variants: the central one, an exit slip of $0.05, time charged in trading days, an exit "
               "spread of 1.7 times the entry spread.")
    if day.flatten_note:
        out.append(day.flatten_note)
    out.append("")
    if not day.lots:
        out.append("No closed `long_term` lot today: nothing to model.")
    else:
        out.append("| Basis | Lot | Side | Paid | Recorded net (after fees) | Exit | Null net, central (range) | P target / stop / flatten "
                   "| Break-even drift in the lot's favour | Drift in favour to the flatten / to the sale (hindsight) "
                   "| Recorded minus null |")
        out.append("|---|---|---|---|---|---|---|---|---|---|---|")
        out.extend(_lot_row(r) for r in day.lots)
    counted = day.counted
    left_out = len(day.lots) - len(counted)
    out.append("")
    if counted:
        low, high = day.range
        be_values = [r.breakeven_pct for r in counted if r.breakeven_pct is not None]
        drifts = [r.realised_flatten_pct for r in counted if r.realised_flatten_pct is not None]
        be_mean, drift_mean = _mean(be_values), _mean(drifts)
        direction = "above" if day.difference >= 0 else "below"
        drift_text = (f"; the stock moved {_pct(drift_mean)} in the lots' favour (mean, to the flatten) against a break-even of "
                      f"{_pct(be_mean)} (mean)" if drift_mean is not None and be_mean is not None else
                      "; the stock's move in the lots' favour or the break-even is not known for these lots")
        out.append(f"Modelled, over {len(counted)} lot(s): recorded {_money(day.recorded_sum)} (after fees); null {_money(day.null_sum)} "
                   f"(range {_money(low)} to {_money(high)}). The day is ${abs(day.difference):,.2f} {direction} the modelled null"
                   f"{drift_text}.")
    else:
        out.append("No lot has a null today, so there is no figure to put beside the recorded net (unknown, not zero).")
    if left_out:
        out.append(f"{left_out} lot(s) are left out of both sums, with the reason in their row.")
    if any(r.hand_sale for r in counted):
        out.append("A lot sold by hand (`operator_manual`) shows its recorded net beside the null of the RULE: the two are not the same "
                   "sale, and a hand sale is not called a loss against the rule.")
    weak = [r for r in counted if r.entry_carried is None or (r.entry_quote_age_s or 0.0) > FRESH_ENTRY_S]
    if weak:
        out.append(f"{len(weak)} of these lot(s) entered on a book row whose carried flag is not recorded (an older book) or whose quote "
                   f"was over {FRESH_ENTRY_S:.0f} s old at the snapshot: the model's spot and entry spread may be older than the fill.")
    out.append("A day is one window: with fewer than 30 independent windows this is insufficient. Modelled: a fair-price null is not "
               "a fill and not a forecast.")
    for line in day.notes:
        out.append(line)
    if day.trend:
        out.append("")
        out.append("Since the first same-day lots (from the day files already written; a day written before this build has no record):")
        out.extend(f"- {line}" for line in day.trend)
    return out


def _num(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(float(value), digits)


def to_json(day: FairPriceDay) -> dict[str, Any]:
    """The ``fair_price`` key of the day's JSON. Additive: no other key changes."""
    low, high = day.range
    return {
        "basis": "modelled", "fees": "after fees", "stop": day.stop, "target": day.target,
        "variants": [{"name": n, "slip": s, "time": c, "exit_spread": m} for n, s, c, m in VARIANTS],
        "day": {"lots": len(day.lots), "counted": len(day.counted), "recorded_sum": day.recorded_sum, "null_sum": day.null_sum,
                "difference": day.difference, "low": low, "high": high, "variant_sums": day.variant_sums,
                "insufficient": "a day is one window; under 30 independent windows this is insufficient"},
        "lots": [{"basis": "modelled", "occ_symbol": r.occ_symbol, "side": r.side, "paid": r.paid, "exit_reason": r.exit_reason,
                  "hand_sale": r.hand_sale, "recorded_net": r.recorded_net, "known": r.known, "why": r.why, "iv": _num(r.iv),
                  "null": r.central, "low": r.low, "high": r.high, "variants": dict(r.variants),
                  "p_target": _num(r.p_target), "p_stop": _num(r.p_stop), "p_flatten": _num(r.p_flatten),
                  "breakeven_pct": _num(r.breakeven_pct), "breakeven_usd": r.breakeven_usd, "breakeven_why": r.breakeven_why,
                  "realised_flatten_pct": _num(r.realised_flatten_pct), "realised_sale_pct": _num(r.realised_sale_pct),
                  "recorded_minus_null": r.recorded_minus_null, "entry_quote_age_s": _num(r.entry_quote_age_s, 1),
                  "entry_carried": r.entry_carried} for r in day.lots],
        "notes": list(day.notes), "flatten_note": day.flatten_note, "trend": list(day.trend),
    }
