"""Two backfills of the opening drive, kept in one comparable schema and
never blended. Both are offline research, not part of the trading loop --
nothing here is called from ``tbot.app`` or from any cycle.

**Part A -- replay the real ledger.** ``replay_real_ledger`` reconstructs the
handful of real fills this bot has actually made, entry paired to its exit,
reading the drive's own recorded reading straight out of ``order_events``'s
``meta`` (written at decision time by ``tbot.app._opening_drive_intents``)
rather than recomputing it. Every :class:`RealTrade` carries
``provenance="recorded"``: these are real fills at real prices, never a model.

**Part B -- replay the drive's fixed rule against years of daily bars.**
``replay_drive_history`` evaluates :mod:`tbot.shadow_learning.compute.opening_drive`'s own
threshold-and-direction condition once per day against
:class:`tbot.data.bars.StockAnalysisBarClient`'s daily closes -- roughly ten
years, ~2,500 sessions -- and scores the outcome with Black-Scholes repricing
at a stated, ASSUMED constant volatility. Every :class:`ModeledTrade` carries
``provenance=MODELED``: **never** read as equal-strength evidence to a real
fill or a forward shadow prediction.

**The approximation, stated precisely, once, here.** Daily bars carry no
09:46-09:58 ET resolution, so the two prices this replay has for day N are its
open and its close. The signal is anchored at the open exactly as the live
rule anchors it -- never the previous close, which the live rule's own
docstring forbids because the overnight gap is already in the price at 09:30 --
and the **close of the same day** stands in for "the later intraday reference"
the live window would have read a few minutes after 09:46. This is a stated
substitution in two ways, not a silent one:

* **Look-ahead within the day.** The live rule decides at ~09:50; this reads a
  price that exists only at 16:00. The direction and magnitude recorded here
  is therefore "how the day actually ended", not "what the drive would have
  known when it acted" -- so this measures a related, coarser question ("did a
  session that moved at least the threshold by its close tend to keep moving
  in that direction") rather than a live-equivalent replay of the 12-minute
  window. Stated, not hidden.
* **THE DIRECTION IS READ OFF THE OUTCOME, so no win rate from this replay is
  evidence about the live rule.** ``move`` is ``(close - open) / open`` and the
  trade is entered at ``open`` and exited at ``close``: the same price that
  decides whether to buy a call or a put is the price the position is sold at.
  It buys a call at the open precisely on the days that closed up. Measured on
  real one-minute bars, 2018-09 to 2024-09, 1,518 sessions: deciding direction
  from the close wins **98.7%** of the time, against **~50%** for the forward
  return from an entry the live rule could actually have made (first crossing of
  the threshold inside 09:46-09:58, held two hours). The gap is look-ahead.

  This was previously described here as a difference in *how often* the rule
  fires, which framed a validity problem as a frequency one, and a verdict of
  "ADMITTED, 56.7%, lower bound 54.6%" was reported off it on 2026-09-17. That
  verdict is withdrawn. The replay is still useful for what it was built to
  measure -- the shape of the modelled option's payoff -- and is not usable as
  evidence that the rule picks direction.

* **It also fires on fewer days than the true window, not more.** The claim that
  a full session's range is wider than the first twelve minutes is right about
  ranges and wrong about this threshold: measured on the same real bars, the
  live 16-28 minute window crosses 0.30% on **97.8%** of sessions against the
  proxy's 89.7%. The median move already reached inside that window is 1.219%,
  four times the threshold, so 0.30% selects almost nothing either way.

The exit is priced at the same day's close for the same reason and carries the
same statement: the live exit ladder caps the hold at ``max_hold_hours`` (2.0),
which lands mid-morning, well before the close this replay uses. Using the
close **can be larger or smaller** than the true ~2-hour move depending on how
the session moved after late morning, and is not assumed to be the same --
it is the only same-day price a daily bar has after the open.

**No lookahead across days.** Only day N's own open and close are used to
decide and price day N's trade; day N+1 and day N-1 are never read for it.

**Drift removal (CLAUDE.md, learning integrity).** TSLA's daily closes carry
this sample's own multi-year mean return, and the drive trades in *both*
directions -- buying calls on an up day, puts on a down day -- so a persistent
uptrend inflates the "up" side and depresses the "down" side by the same
amount that made a falling week look like a 2026-09-16 short "edge". The
sample's own mean daily return is subtracted from the terminal price used to
reprice the option (never from the signal test, which must see what the live
rule would have seen) before a trade is scored win or loss, and both the raw
and the drift-removed result are kept so the size of the correction is visible
rather than only its effect.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import sqlite3
import statistics
from dataclasses import dataclass

from tbot.compute.greeks import bs_delta, bs_price
from tbot.learning.evidence import Claim, independent_windows
from tbot.risk.exits import SESSION_HOURS
from tbot.shadow_learning.compute.opening_drive import _MOVE_EPS
from tbot.storage.db import stamp_order_key

log = logging.getLogger(__name__)

__all__ = [
    "ASSUMED_FRICTION_USD",
    "ASSUMED_IV",
    "DIRECTION_FROM_OUTCOME",
    "ENTRY_OFFSET_MIN",
    "MODELED",
    "REAL",
    "TARGET_ABS_DELTA",
    "DailyBar",
    "ModeledTrade",
    "RealTrade",
    "claim_from_drive_replay",
    "claim_from_real_ledger",
    "read_only_connect",
    "replay_drive_history",
    "replay_real_ledger",
]

REAL = "recorded"
"""Provenance label for :class:`RealTrade`. These are real fills."""

MODELED = "MODEL-REPRICED, ASSUMED IV"
"""Provenance label for :class:`ModeledTrade`. Never equal-strength to REAL."""

# ---- stated assumptions for Part B, all ASSUMED and all overridable -------
ASSUMED_IV = 0.70
"""Constant implied volatility used to price every synthetic contract.

No historical per-day IV exists before 2026-09-16 (the option-book recorder's
first day). 70% is the midpoint of this repository's own two measurements of
the FRONT expiry on the captured 2026-09-03 TSLA book -- 82.8% implied on the
nearest expiry against a 72.9% at-the-money median for that same expiry -- and
this replay trades the nearest allowed tenor (:data:`DTE_ASSUMED`), which is
the front. A single constant across 2,513 sessions is known to be wrong on any
individual day; see the module docstring's note on earnings and macro days.
"""

DTE_ASSUMED = 1
"""Days to expiry for the synthetic contract. The floor the live selector
enforces (``opening_drive.MIN_DTE``) and, per that module's own live-ledger
measurement, what the account actually bought on 7 of 9 real entries -- so
this is the realistic case, not the best one the selector sometimes reaches by
skipping a RICH front (which needs a live vol surface this replay does not
have)."""

TARGET_ABS_DELTA = 0.30
"""Delta the synthetic strike is solved for. Inside the live band (0.08-0.65)
and below its midpoint, matching the direction "highest delta wins among what
survives the lab budget" pushes selection toward -- a $125 lab budget buys a
higher-delta contract only close to the money."""

ASSUMED_FRICTION_USD = 30.0
"""Round-trip friction charged per synthetic trade, in dollars, one contract.
The midpoint of CLAUDE.md's own measured range ($15-46 a round trip)."""

ENTRY_OFFSET_MIN = 22.0
"""Minutes after the open the synthetic entry is dated at -- the midpoint of
the live window (09:46-09:58 ET, i.e. 16-28 minutes after a 09:30 open)."""


def read_only_connect(path: str) -> sqlite3.Connection:
    """Open a SQLite file for reading only. Never writes, never migrates.

    Used to open the LIVE bot's ``tbot.sqlite3`` from this offline replay
    without risking a write to a database a running process owns. WAL mode
    (which that database runs in) allows a read-only connection to proceed
    concurrently with the writer.
    """
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


# --------------------------------------------------------- Part A: the real ledger
@dataclass(frozen=True, slots=True)
class RealTrade:
    """One real round trip, entry paired to its exit. ``provenance="recorded"``."""

    provenance: str
    occ_symbol: str
    right: str
    strike: float
    expiry: dt.date
    entry_at: dt.datetime
    entry_price: float
    venue: str | None
    exit_at: dt.datetime | None
    exit_price: float | None
    quantity: int
    drive_direction: str | None
    drive_move: float | None
    drive_session_open: float | None
    confidence: float | None
    resolved: bool
    pnl_dollars: float | None
    pnl_pct: float | None
    win: bool | None


def _entry_meta(conn: sqlite3.Connection, order_id: str) -> dict:
    row = conn.execute(
        "SELECT payload_json FROM order_events WHERE order_id = ? "
        "ORDER BY seq LIMIT 1", (order_id,)).fetchone()
    if row is None or not row["payload_json"]:
        return {}
    try:
        return json.loads(row["payload_json"]).get("meta") or {}
    except (TypeError, ValueError):
        return {}


def replay_real_ledger(conn: sqlite3.Connection, *,
                       strategy: str = "opening_drive") -> list[RealTrade]:
    """Reconstruct every real round trip for ``strategy`` from the live ledger.

    A round trip is a long (``qty > 0``) fill closed by later short
    (``qty < 0``) fills on the *same* ``occ_symbol`` **at the same venue** --
    FIFO by ``filled_at``, contract by contract. A short fill of ``-N`` closes
    N contracts from the oldest open lots at its venue, and one row is returned
    per (entry lot, exit fill) pair with ``quantity`` the contracts it matched.
    A simulator fill never closes a Webull lot: on 2026-09-22 a simulator exit
    of qty -1/-2/-3 did exactly that on the live ledger, the Webull lots were
    reported at simulator prices and the three real Webull closes vanished.
    Every lot is queued whatever its strategy, because an exit sells the oldest
    lot at its venue whoever bought it; only ``strategy``'s lots are returned.
    An entry with contracts still unmatched is returned with ``resolved=False``
    and every exit field ``None`` -- an open position is real information, not
    a row to omit. ``venue`` on each row is where both legs filled; a row with
    ``venue="simulator"`` carries the simulator's modelled fill prices and a
    reader must not blend it with a venue's (the CLI reports them apart).

    The drive's own reading at entry is read from ``order_events.meta.drive``,
    written once at decision time, never recomputed -- exactly as instructed:
    recomputing it here could silently disagree with what was actually acted
    on if the live threshold has since changed.
    """
    rows = conn.execute(
        """SELECT f.fill_id, f.order_id, oc.occ_symbol, oc.right, oc.strike,
                  oc.expiry, f.qty, f.price, f.filled_at, f.venue
             FROM fill f JOIN option_contract oc
               ON oc.contract_id = f.contract_id
            ORDER BY f.fill_id ASC""").fetchall()

    # FIFO pairing needs the order the fills HAPPENED in. This was
    # `ORDER BY f.filled_at ASC` -- a TEXT sort, with no tie-break at all --
    # which is chronological only while every stamp is spelled in one offset:
    # `10:45:00-04:00` (14:45 UTC) sorts before `14:30:00+00:00`, so an exit was
    # paired before the buy it closes and the buy was reported as still open.
    # Sorted on the parsed instant, stable over `fill_id`; a stamp that names no
    # instant is placed by what the fill did (an undated buy first, an undated
    # sell last -- `db.instant_sort_key`) and once-logged.
    rows = sorted(rows, key=lambda r: stamp_order_key(
        "replay_real_ledger", f"fill {r['fill_id']}", r["filled_at"], r["qty"]))

    # One FIFO queue per (venue, contract): a position exists at one venue, so
    # an exit can only close a lot bought there. Keyed on the contract alone,
    # a simulator exit closed three Webull lots on the live ledger at the
    # simulator's prices and the real Webull closes were dropped. Each queue
    # entry is [row, contracts still open, belongs to `strategy`]. EVERY long
    # lot is queued, whatever
    # its strategy, because an exit sells the oldest lot at that venue whoever
    # bought it; only this strategy's lots are reported.
    open_legs: dict[tuple[str | None, str], list[list]] = {}
    trades: list[RealTrade] = []

    def _mine(entry: sqlite3.Row) -> bool:
        meta = _entry_meta(conn, entry["order_id"])
        return str(meta.get("strategy") or meta.get("carried_by") or "") == strategy

    def _trade(entry: sqlite3.Row, qty: int, exit_row: sqlite3.Row | None) -> RealTrade:
        entry_meta = _entry_meta(conn, entry["order_id"])
        drive = entry_meta.get("drive") or {}
        entry_price = float(entry["price"])
        resolved = exit_row is not None
        exit_price = float(exit_row["price"]) if resolved else None
        pnl_dollars = ((exit_price - entry_price) * 100.0 * qty) if resolved else None
        pnl_pct = (exit_price / entry_price - 1.0) if resolved and entry_price else None
        return RealTrade(
            provenance=REAL, occ_symbol=entry["occ_symbol"], right=entry["right"],
            strike=float(entry["strike"]),
            expiry=dt.date.fromisoformat(entry["expiry"]),
            entry_at=dt.datetime.fromisoformat(entry["filled_at"]),
            entry_price=entry_price, venue=entry["venue"],
            exit_at=dt.datetime.fromisoformat(exit_row["filled_at"]) if resolved else None,
            exit_price=exit_price, quantity=qty,
            drive_direction=drive.get("direction"), drive_move=drive.get("move"),
            drive_session_open=drive.get("session_open"),
            confidence=entry_meta.get("confidence"), resolved=resolved,
            pnl_dollars=pnl_dollars, pnl_pct=pnl_pct,
            win=(pnl_dollars > 0) if resolved else None)

    for r in rows:
        key = (r["venue"], r["occ_symbol"])
        if r["qty"] > 0:
            open_legs.setdefault(key, []).append([r, int(r["qty"]), _mine(r)])
            continue
        # A short fill sells abs(qty) contracts, oldest lot at its own venue
        # first. An exit with nothing open at its venue closes nothing here.
        to_close = abs(int(r["qty"]))
        queue = open_legs.get(key) or []
        while to_close > 0 and queue:
            lot = queue[0]
            matched = min(to_close, lot[1])
            if lot[2]:
                trades.append(_trade(lot[0], matched, r))
            lot[1] -= matched
            to_close -= matched
            if lot[1] == 0:
                queue.pop(0)

    # Anything left in `open_legs` is a position with no exit yet.
    for queue in open_legs.values():
        for entry, remaining, mine in queue:
            if mine:
                trades.append(_trade(entry, remaining, None))

    trades.sort(key=lambda t: t.entry_at)
    return trades


def claim_from_real_ledger(trades: list[RealTrade], *, base_rate: float,
                           break_even: float) -> Claim | None:
    """A :class:`Claim` for the real ledger, or ``None`` with nothing resolved.

    ``None`` only when there is not one resolved trade to count -- a Claim
    with ``n=0`` would be a fabricated field. Below the 30-observation floor
    this still returns a Claim with its true ``n``, and it is
    :func:`tbot.learning.evidence.admits` that refuses it as insufficient: the
    floor is enforced in one place, not re-implemented here. (This docstring
    previously promised ``None`` below the floor, which the code never did.)
    ``drift_removed=False`` also means ``admits`` refuses it at any ``n`` until
    a real-ledger drift is measured.
    """
    resolved = [t for t in trades if t.resolved and t.win is not None]
    if len(resolved) < 1:
        return None
    wins = sum(1 for t in resolved if t.win)
    return Claim(
        name="opening_drive (real ledger)", wins=wins, n=len(resolved),
        base_rate=base_rate, break_even=break_even, hypotheses_tested=1,
        out_of_sample=True,  # every one of these was a real, forward decision
        drift_removed=False,  # too few real fills to measure a sample drift
    )


# --------------------------------------------------- Part B: the daily-bar backtest
@dataclass(frozen=True, slots=True)
class DailyBar:
    date: dt.date
    open: float
    close: float


def daily_bars_from_rows(rows: list[dict]) -> list[DailyBar]:
    """Parse StockAnalysisBarClient's raw ``data`` rows into :class:`DailyBar`.

    The vendor's daily rows carry ``t`` as an ISO date string (``"2026-09-16"``),
    unlike its intraday rows, which stamp an epoch read as Eastern wall-clock
    (:func:`tbot.data.bars.eastern_from_vendor_epoch`) -- verified directly
    against the live endpoint 2026-09-17. A row missing an open or a close has
    no price and is dropped, matching :func:`tbot.data.bars.parse_sa_candles`.
    """
    out: list[DailyBar] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        o, c, t = row.get("o"), row.get("c"), row.get("t")
        if o is None or c is None or not t:
            continue
        try:
            out.append(DailyBar(date=dt.date.fromisoformat(str(t)[:10]),
                                open=float(o), close=float(c)))
        except ValueError:
            continue
    out.sort(key=lambda b: b.date)
    return out


@dataclass(frozen=True, slots=True)
class ModeledTrade:
    """One day's replay of the drive's rule. ``provenance=MODELED`` always."""

    provenance: str
    date: dt.date
    move: float
    fires: bool
    direction: str
    entry_price: float
    strike: float
    delta_at_entry: float
    dte: int
    iv_assumed: float
    exit_price_raw: float
    win_raw: bool
    exit_price_drift_removed: float
    win: bool
    pnl_dollars: float
    pnl_pct: float


def _solve_strike(spot: float, t: float, iv: float, right: str,
                  target_signed_delta: float) -> float:
    """The strike whose Black-Scholes delta is ``target_signed_delta``.

    Bisection, not a closed form: ``bs_delta(..., K, ...)`` is monotonically
    decreasing in ``K`` for both a call (positive delta, 1 -> 0 as K rises) and
    a put (negative delta, 0 -> -1 as K rises), so one search handles both
    sides once the target is signed (positive for a call, negative for a put).
    """
    lo, hi = spot * 0.05, spot * 4.0
    for _ in range(100):
        mid = (lo + hi) / 2.0
        f = bs_delta(spot, mid, t, iv, right) - target_signed_delta
        if f > 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def replay_drive_history(bars: list[DailyBar], *,
                         threshold: float,
                         iv_assumed: float = ASSUMED_IV,
                         dte: int = DTE_ASSUMED,
                         target_abs_delta: float = TARGET_ABS_DELTA,
                         friction_usd: float = ASSUMED_FRICTION_USD,
                         ) -> list[ModeledTrade]:
    """Replay the opening drive's fixed rule over every day in ``bars``.

    Point-in-time: each day's signal and outcome use only that day's own open
    and close (see the module docstring for exactly what "close" stands in
    for, and why). ``threshold`` should be
    ``config.get("opening_drive_move_threshold", DEFAULTS["opening_drive_move_threshold"])`` and
    :data:`tbot.shadow_learning.compute.opening_drive._MOVE_EPS` is applied exactly as the live
    ``read_drive`` applies it, imported rather than retyped so the two cannot
    drift apart.

    Returns one :class:`ModeledTrade` for **every** day, ``fires`` marking
    which ones the threshold actually admits -- the non-firing days are what
    :func:`claim_from_drive_replay`'s unconditioned base rate is measured over.

    Drift removal (see module docstring): the sample's own mean daily return
    is computed once over every bar with a valid entry price and subtracted
    from the terminal price used to reprice the option, so a persistent trend
    common to the whole 10-year window cannot pass itself off as the rule's
    own edge. Both the raw and the drift-removed outcome are kept.
    """
    if not bars:
        return []
    valid_returns = [(b.close / b.open) - 1.0 for b in bars if b.open > 0]
    mean_return = statistics.fmean(valid_returns) if valid_returns else 0.0

    entry_t = dte / 365.0
    elapsed_years = (SESSION_HOURS - ENTRY_OFFSET_MIN / 60.0) / (24.0 * 365.0)
    exit_t = max(entry_t - elapsed_years, 1.0 / (365.0 * 24.0))

    out: list[ModeledTrade] = []
    for b in bars:
        if b.open <= 0 or b.close <= 0:
            continue
        move = (b.close - b.open) / b.open
        fires = abs(move) + _MOVE_EPS >= threshold
        direction = "up" if move > 0 else "down"
        right = "C" if direction == "up" else "P"
        signed_target = target_abs_delta if right == "C" else -target_abs_delta

        strike = _solve_strike(b.open, entry_t, iv_assumed, right, signed_target)
        delta_at_entry = bs_delta(b.open, strike, entry_t, iv_assumed, right)
        entry_price = bs_price(b.open, strike, entry_t, iv_assumed, right)
        if entry_price <= 0:
            continue

        raw_exit_spot = b.close
        drift_removed_return = move - mean_return
        adjusted_exit_spot = b.open * (1.0 + drift_removed_return)

        exit_price_raw = bs_price(raw_exit_spot, strike, exit_t, iv_assumed, right)
        exit_price_dr = bs_price(max(adjusted_exit_spot, 0.01), strike, exit_t,
                                 iv_assumed, right)

        pnl_dollars_raw = (exit_price_raw - entry_price) * 100.0 - friction_usd
        pnl_dollars_dr = (exit_price_dr - entry_price) * 100.0 - friction_usd
        pnl_pct_dr = exit_price_dr / entry_price - 1.0

        out.append(ModeledTrade(
            provenance=MODELED, date=b.date, move=move, fires=fires,
            direction=direction, entry_price=entry_price, strike=strike,
            delta_at_entry=delta_at_entry, dte=dte, iv_assumed=iv_assumed,
            exit_price_raw=exit_price_raw, win_raw=(pnl_dollars_raw > 0),
            exit_price_drift_removed=exit_price_dr,
            win=(pnl_dollars_dr > 0), pnl_dollars=pnl_dollars_dr,
            pnl_pct=pnl_pct_dr))
    return out


def _break_even_from_sample(trades: list[ModeledTrade]) -> float | None:
    """The hit rate at which this sample's own win/loss sizes stop losing
    money, after the assumed friction is already in ``pnl_dollars``.

    Standard expectancy algebra: at hit rate ``p``, expected P&L is
    ``p*avg_win + (1-p)*(-avg_loss)``; solved for the ``p`` that zeroes it.
    ``None`` when the sample has only wins or only losses, because there is no
    finite break-even hit rate to compute from a one-sided sample.
    """
    wins = [t.pnl_dollars for t in trades if t.win]
    losses = [-t.pnl_dollars for t in trades if not t.win]
    if not wins or not losses:
        return None
    avg_win = statistics.fmean(wins)
    avg_loss = statistics.fmean(losses)
    if avg_win + avg_loss <= 0:
        return None
    return avg_loss / (avg_win + avg_loss)


DIRECTION_FROM_OUTCOME = (
    "the replay's direction is read off the outcome: the close that picks "
    "call or put is the price the position is sold at, so no win rate from it "
    "is evidence that the rule picks direction (see the module docstring)")
"""Why :func:`claim_from_drive_replay` never returns a :class:`Claim`."""


def claim_from_drive_replay(trades: list[ModeledTrade]) -> tuple[Claim | None, dict]:
    """The daily-bar backfill's numbers, and **never** a direction Claim.

    Returns ``(None, detail)`` on every input. This used to return a
    :class:`Claim` marked ``out_of_sample=True`` whenever a break-even could be
    computed, and :func:`tbot.learning.evidence.admits` ADMITTED it: the audit
    of 2026-09-22 put a 2,500-day zero-drift random walk through it and got
    "lower bound 71.2% clears both the 67.5% base rate ... over 2310
    independent observations". Nothing picks direction on a random walk; that
    was the look-ahead the module docstring describes. The replay's outcome was
    known when its direction was chosen, which is the one thing
    ``out_of_sample`` asks, so there is no honest Claim to build and none is.

    ``detail`` always carries the raw numbers -- they still describe the
    modelled option's payoff shape, which is what the replay is good for -- and
    ``detail["refused_reason"]`` says why there is no verdict, per "refusing to
    conclude is a valid outcome".

    * ``n`` / ``independent_n``: :func:`tbot.learning.evidence.independent_windows`
      with ``hold_bars=1``, because this replay's entry and exit never cross a
      day boundary (see the module docstring) -- so firing days are already
      non-overlapping and this call is an identity.
    * ``base_rate``: the win rate of the SAME drift-removed Black-Scholes
      replay applied to every day regardless of whether the threshold fired.
    * ``break_even``: :func:`_break_even_from_sample`, over the fired sample's
      own win/loss dollar sizes; ``None`` on a one-sided sample.
    """
    fired = [t for t in trades if t.fires]
    unconditioned_wins = sum(1 for t in trades if t.win)
    # An empty replay has measured nothing -- None, never a fabricated 0.0
    # (CLAUDE.md 2, "Unknown is not zero").
    base_rate = (unconditioned_wins / len(trades)) if trades else None
    wins = sum(1 for t in fired if t.win)
    n = len(fired)
    independent_n = independent_windows(n, hold_bars=1)
    break_even = _break_even_from_sample(fired)

    detail = {
        "n": n, "independent_n": independent_n, "wins": wins,
        "base_rate": base_rate, "break_even": break_even,
        "total_days": len(trades),
    }
    detail["refused_reason"] = DIRECTION_FROM_OUTCOME
    if break_even is None:
        detail["refused_reason"] += ("; also, break-even could not be computed: "
                                     "the fired sample is one-sided (all wins "
                                     "or all losses)")
    return None, detail
