"""The live shadow book: what the selector WOULD have bought for every fire, graded by the real ladder.

Docs/strategy-space.md section 6. Every firing side opens a shadow trade, traded or not: the contract the
selector would buy, at the current **ask**; it closes when the bot's own exit ladder
(``tbot.risk.exits.should_exit``) says so, at the current **bid**, with the fees the pessimistic
simulator charges. A closed trade whose quotes were fresh joins the option tier of the evidence
(``evidence.table``). Why it exists: on 2 Nov the opening drive froze, stopped trading, so stopped
grading, so stayed demoted for ever. Shadow grading keeps every strategy's evidence moving.

**The ladder is called, never copied.** :func:`exit_decision` hands ``should_exit`` what
``Engine._run_exits`` hands it for a held lot: the mark (the quote's mid) and ``sellable_mark`` of it,
the printed bid, the quote's age, the contract's expiry and theta, the release-aware rules built from
the same config keys ``app.build`` reads (:func:`exit_rules_from_config`, held to ``app.py`` by a test),
the give-back rung's verdict from ``exit_arms.giveback_step``, the trailing stop from the same three
pure functions ``Engine._trail_step`` uses, the loser cut's peak, and the chart-reading verdict.
Memory the ladder needs across cycles (the give-back peak, the trail's high-water mark and stop, the
loser cut's peak) is kept per trade in :class:`ShadowExitState`, written to the book's file whenever it
changes, and read back at boot. The hold clock is the trade's own entry time, which is on the file.

**Where it sells.** At the PRINTED bid of the very quote the ladder decided on, in the same cycle:
that is when the engine strikes a sell (``Engine._run_exits`` builds the order from the quote it just
decided on), and docs/strategy-space.md section 6 says "at the current bid". The backtest's option tier
(group G2) decides on one observation and fills on the NEXT one, which is about one cycle's bid change
more pessimistic; the two are pooled in one tier, so the difference is stated here and not hidden.

**What the shadow cannot see.** The engine's spot trail, minute volatility, the snapshot's spot and
per-contract quote age, and the closed 1-minute bars live inside the engine and the bar stage. The caller
passes them in an :class:`ExitContext`; whatever it leaves out is *unknown*, handled the way the engine
handles an unknown: no hold extension, no trailing stop, no chart verdict, and a quote whose age is
unknown counts as stale. It is never guessed.

**Honest evidence.** A quote that is missing, one-sided, crossed, for another contract than the trade's or
older than the freshness limit the engine uses (``ExitRules.trail_max_quote_age_s``) never exits a trade
that cycle, and flags it. A fire is only ever opened on a contract of its own side (a call fire on a
call, a put fire on a put): the book is handed the contract and checks it. A trade is
also flagged when it lived across a restart, when more than ``OBSERVATION_GAP_S`` passed with no reading,
when it was carried overnight, or when its exit decision failed: an outage is not a market condition
(CLAUDE.md section 5). A flagged trade is still closed and shown, and never counted as evidence.

**Writer / cycle.** ``live.py``'s ``after`` stage (group G3b) runs every in-session cycle: ``step`` first
(exits run before entries, as in the engine), then ``open_for`` for this cycle's fires. **Reader /
visible.** ``evidence.table`` (closed, non-stale trades only) and the page's per-box shadow block.
**Restart.** One JSONL file; every open, state change and close appends one line; on load the last line
per natural key (strategy, side, bar end) wins, a corrupt line is skipped and counted, and a torn last line
never swallows the next write.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import os
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from tbot.broker.fees import round_trip_fees
from tbot.compute.timeto import market_date
from tbot.data.chain import parse_occ_symbol
from tbot.risk.exit_arms import ArmState, giveback_step
from tbot.risk.exits import (
    ExitRules,
    TrendVerdict,
    desired_stop,
    donchian_trend_verdict,
    event_aware_rules,
    sellable_mark,
    should_exit,
    trail_distance,
    update_high_water_mark,
)
from tbot.risk.loser_cut import PeakState, fresh_state
from tbot.risk.loser_cut import observe as observe_peak
from tbot.shadow_learning.strategy_space.types import SIDES, Fire, ShadowTrade

log = logging.getLogger(__name__)

__all__ = [
    "OBSERVATION_GAP_S",
    "ExitContext",
    "ShadowBook",
    "ShadowExitState",
    "exit_decision",
    "exit_rules_from_config",
]

OBSERVATION_GAP_S = 300.0
"""The longest stretch of a trade's life that may go unread: five one-minute cycles. The same limit the
loser cut applies to a bid path (``tbot.risk.loser_cut.MAX_GAP_S``); longer, and what the contract did
in between is unknown."""

_RECORD_VERSION = 1
_MAX_STALE_REASONS = 6


# ------------------------------------------------------------------------------- small helpers
def _require_aware(ts: Any, what: str) -> None:
    if not isinstance(ts, dt.datetime) or ts.tzinfo is None or ts.utcoffset() is None:
        raise ValueError(f"{what} must be a timezone-aware datetime")


def _iso(ts: dt.datetime | None) -> str | None:
    return None if ts is None else ts.astimezone(dt.UTC).isoformat()


def _from_iso(text: Any) -> dt.datetime:
    if not isinstance(text, str):
        raise ValueError("a timestamp is not text")
    ts = dt.datetime.fromisoformat(text)
    _require_aware(ts, "a stored timestamp")
    return ts


def _finite(x: Any) -> bool:
    return not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(x)


def _num(x: Any) -> float | None:
    """A finite number or ``None`` (JSON has no NaN that survives a strict reader)."""
    return float(x) if _finite(x) else None


def _key(strategy_id: str, side: str, bar_end: dt.datetime) -> str:
    """The natural key (docs/strategy-space.md section 6), spelled in UTC so a timezone spelling
    can never make one signal two trades."""
    return f"{strategy_id}|{side}|{bar_end.astimezone(dt.UTC).isoformat()}"


def _key_of(trade: ShadowTrade) -> str:
    return _key(trade.strategy_id, trade.side, trade.bar_end)


def _occ(symbol: Any) -> str:
    """An OCC symbol without the space padding some vendors add; anything that is not text is empty."""
    return symbol.replace(" ", "") if isinstance(symbol, str) else ""


def _not_this_side(side: str, contract: Any) -> str | None:
    """Why ``contract`` is not what a ``side`` fire buys, or ``None`` when it is: a call fire buys a call
    and a put fire buys a put. The book does not choose the contract, so it checks the one it is given
    instead of trusting that the caller mapped the direction the right way round."""
    try:
        right = parse_occ_symbol(contract)[2]
    except (ValueError, TypeError, AttributeError):
        return "is not an OCC symbol"
    if right == ("C" if side == "call" else "P"):
        return None
    return f"is a {'call' if right == 'C' else 'put'}"


def _fees(exit_bid: float, exit_at: dt.datetime) -> float:
    """One contract's round-trip fees, from the model the bot's pessimistic simulator charges.

    ``tbot.broker.simulator`` prices a fill with ``schedule_for(market_date(ts))``: ``buy_fees(n)`` on a
    buy and ``sell_fees(n, notional)`` on a sell. ``tbot.broker.fees.round_trip_fees`` is that same pair
    for ``n`` contracts, with the sale's notional taken from the exit price, on the Eastern market date.
    """
    return round_trip_fees(1, 1, exit_bid, market_date(exit_at))


# ------------------------------------------------------------------------------ per-trade memory
@dataclass
class ShadowExitState:
    """What the ladder needs to remember about one open shadow trade between cycles.

    Mutable on purpose: :func:`exit_decision` updates it in place, and :meth:`ShadowBook.step` writes it
    to the book's file when something that matters across a restart changed. ``giveback.high`` is the
    highest fresh printed bid since the fill (the give-back rung's peak); ``trail_hwm`` and
    ``trail_last_stop`` are the trailing stop's high-water mark and last confirmed stop; ``loser`` is the
    loser cut's bid path; ``saw_stale`` says an input to an exit decision was not trustworthy.
    """

    giveback: ArmState = field(default_factory=ArmState)
    trail_hwm: float | None = None
    trail_last_stop: float | None = None
    trail_prev: tuple[dt.datetime, float, float | None] | None = None
    loser: PeakState | None = None
    saw_stale: bool = False
    stale_why: list[str] = field(default_factory=list)
    last_seen_at: dt.datetime | None = None
    """When the exit stage last looked at this trade, in this process only (never stored)."""

    def mark_stale(self, why: str) -> None:
        """Note that an input to an exit decision was not trustworthy; the trade is not evidence."""
        self.saw_stale = True
        if why not in self.stale_why and len(self.stale_why) < _MAX_STALE_REASONS:
            self.stale_why.append(why)

    def material(self) -> tuple:
        """The parts that must reach the file: if these are unchanged nothing is written."""
        loser = None if self.loser is None else (self.loser.peak, self.loser.established)
        return (self.giveback.high, self.trail_hwm, self.trail_last_stop, loser, self.saw_stale,
                tuple(self.stale_why))

    def to_json(self) -> dict[str, Any]:
        g = self.giveback
        prev = None if g.prev is None else [_iso(g.prev[0]), _num(g.prev[1])]
        tp = self.trail_prev
        loser = self.loser
        return {
            "giveback": {"high": _num(g.high), "prev": prev, "prev_age_s": _num(g.prev_age_s),
                         "unevaluable_cycles": int(g.unevaluable_cycles)},
            "trail": {"hwm": _num(self.trail_hwm), "last_stop": _num(self.trail_last_stop),
                      "prev": None if tp is None else [_iso(tp[0]), _num(tp[1]), _num(tp[2])]},
            "loser": None if loser is None else {
                "peak": _num(loser.peak), "last_at": _iso(loser.last_at),
                "established": bool(loser.established), "why": loser.why},
            "saw_stale": self.saw_stale, "stale_why": list(self.stale_why),
        }

    @classmethod
    def from_json(cls, raw: Any) -> ShadowExitState:
        if not isinstance(raw, dict):
            raise ValueError("the saved state is not an object")
        g, t, lo = raw["giveback"], raw["trail"], raw.get("loser")
        gprev = g.get("prev")
        arm = ArmState(
            high=_num(g.get("high")),
            prev=None if gprev is None else (_from_iso(gprev[0]), float(gprev[1])),
            prev_age_s=_num(g.get("prev_age_s")), unevaluable_cycles=int(g.get("unevaluable_cycles", 0)))
        tprev = t.get("prev")
        trail_prev = None if tprev is None else (_from_iso(tprev[0]), float(tprev[1]), _num(tprev[2]))
        loser = None if lo is None else PeakState(
            peak=_num(lo.get("peak")), last_at=_from_iso(lo["last_at"]),
            established=bool(lo["established"]), why=str(lo.get("why", "")))
        if not isinstance(raw.get("stale_why", []), list):
            raise ValueError("stale_why is not a list")
        return cls(giveback=arm, trail_hwm=_num(t.get("hwm")), trail_last_stop=_num(t.get("last_stop")),
                   trail_prev=trail_prev, loser=loser, saw_stale=raw["saw_stale"] is True,
                   stale_why=[str(x) for x in raw.get("stale_why", [])][:_MAX_STALE_REASONS])


# ----------------------------------------------------------------------------- trade <-> line
def _trade_to_json(t: ShadowTrade) -> dict[str, Any]:
    return {
        "strategy_id": t.strategy_id, "side": t.side, "bar_end": _iso(t.bar_end),
        "contract": t.contract, "entry_at": _iso(t.entry_at), "entry_ask": t.entry_ask,
        "exit_at": _iso(t.exit_at), "exit_bid": t.exit_bid, "exit_reason": t.exit_reason,
        "pnl_dollars": t.pnl_dollars, "would_be_blocked_by": t.would_be_blocked_by,
        "stale_quotes": t.stale_quotes,
    }


def _trade_from_json(raw: Any) -> ShadowTrade:
    """A trade from a stored line; any inconsistency is a ValueError (the line is then corrupt)."""
    if not isinstance(raw, dict):
        raise ValueError("a trade is not an object")
    sid, side, contract = raw["strategy_id"], raw["side"], raw["contract"]
    if not isinstance(sid, str) or not sid or side not in SIDES or not isinstance(contract, str) \
            or not contract:
        raise ValueError("a trade has no strategy, side or contract")
    ask = raw["entry_ask"]
    if not _finite(ask) or ask <= 0:
        raise ValueError("a trade has no usable entry price")
    exit_at = raw["exit_at"]
    exit_bid, pnl, reason = raw["exit_bid"], raw["pnl_dollars"], raw["exit_reason"]
    if exit_at is None:
        if exit_bid is not None or pnl is not None or reason is not None:
            raise ValueError("an open trade carries a result")
    elif not (_finite(exit_bid) and exit_bid >= 0 and _finite(pnl) and isinstance(reason, str)
              and reason):
        raise ValueError("a closed trade has no usable result")
    blocked = raw["would_be_blocked_by"]
    if blocked is not None and not isinstance(blocked, str):
        raise ValueError("would_be_blocked_by is not text")
    if not isinstance(raw["stale_quotes"], bool):
        raise ValueError("stale_quotes is not a boolean")
    return ShadowTrade(
        strategy_id=sid, side=side, bar_end=_from_iso(raw["bar_end"]), contract=contract,
        entry_at=_from_iso(raw["entry_at"]), entry_ask=float(ask),
        exit_at=None if exit_at is None else _from_iso(exit_at),
        exit_bid=None if exit_bid is None else float(exit_bid), exit_reason=reason,
        pnl_dollars=None if pnl is None else float(pnl), would_be_blocked_by=blocked,
        stale_quotes=raw["stale_quotes"])


def _parse_verdict(verdict: Any) -> tuple[str, float] | None:
    """``(reason, exit_bid)`` from what ``decide`` returned, or ``None`` if it is not a usable sale."""
    if not isinstance(verdict, (tuple, list)) or len(verdict) != 2:
        return None
    reason, bid = verdict
    if not isinstance(reason, str) or not reason or not _finite(bid) or bid < 0:
        return None
    return reason, float(bid)


# --------------------------------------------------------------------------------- the book
class ShadowBook:
    """The shadow trades of every fire, on one JSONL file. See the module docstring."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._trades: dict[str, ShadowTrade] = {}
        self._states: dict[str, ShadowExitState] = {}
        self._written: dict[str, tuple] = {}
        self._needs_newline = False
        self.corrupt_lines = 0
        """Lines skipped on load because they could not be read. Shown, never raised."""
        self.write_failures = 0
        """Appends the disk refused. The trade stays in memory; a restart would lose it."""
        self.unreadable_reason: str | None = None
        self._load()

    # ------------------------------------------------------------------ durability
    def _load(self) -> None:
        try:
            if not self.path.exists():
                return
            text = self.path.read_bytes().decode("utf-8", errors="replace")
        except OSError as exc:
            self.unreadable_reason = f"{self.path} could not be read: {type(exc).__name__}: {exc}"
            log.error("shadow book unreadable; it starts empty: %s", self.unreadable_reason)
            return
        self._needs_newline = bool(text) and not text.endswith("\n")
        for line in text.split("\n"):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                if not isinstance(rec, dict) or rec.get("v") != _RECORD_VERSION \
                        or rec.get("event") not in ("open", "state", "close"):
                    raise ValueError("not a shadow record")
                trade = _trade_from_json(rec["trade"])
                if rec.get("key") != _key_of(trade) or (rec["event"] == "close") != trade.closed:
                    raise ValueError("the record does not match its trade")
                state = None if rec.get("state") is None else ShadowExitState.from_json(rec["state"])
            except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError,
                    RecursionError):
                self.corrupt_lines += 1
                continue
            key = _key_of(trade)
            self._trades[key] = trade                     # the last line per natural key wins
            if state is not None:
                self._states[key] = state
        if self.corrupt_lines:
            log.error("shadow book: %d unreadable line(s) in %s were skipped", self.corrupt_lines,
                      self.path)
        for key, trade in self._trades.items():
            if trade.closed:
                self._states.pop(key, None)
                continue
            state = self._states.setdefault(key, ShadowExitState())
            self._written[key] = state.material()
            # The process that watched this trade is gone; what it did between its last write and now
            # is unknown, so the trade is shown and managed but never graded as evidence.
            state.mark_stale("the process restarted while this trade was open")
            state.last_seen_at = None

    def _append(self, event: str, trade: ShadowTrade, state: ShadowExitState | None) -> None:
        rec = {"v": _RECORD_VERSION, "event": event, "key": _key_of(trade),
               "trade": _trade_to_json(trade), "state": None if state is None else state.to_json()}
        line = json.dumps(rec, sort_keys=True, separators=(",", ":"), allow_nan=False)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                if self._needs_newline:
                    fh.write("\n")                  # end a torn last line instead of gluing onto it
                fh.write(line + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            self._needs_newline = False
        except OSError as exc:
            self.write_failures += 1
            # A write that failed half way leaves a torn line; the next record starts on a new one.
            self._needs_newline = True
            log.error("could not append to the shadow book; a restart before the next write would "
                      "lose this record: %s", exc)

    def _persist_if_changed(self, key: str, trade: ShadowTrade, state: ShadowExitState) -> None:
        material = state.material()
        if self._written.get(key) != material:
            self._append("state", trade, state)
            self._written[key] = material

    # ------------------------------------------------------------------ readers
    def open_trades(self) -> list[ShadowTrade]:
        with self._lock:
            return sorted((t for t in self._trades.values() if not t.closed),
                          key=lambda t: (t.entry_at, _key_of(t)))

    def closed_trades(self) -> list[ShadowTrade]:
        with self._lock:
            return sorted((t for t in self._trades.values() if t.closed),
                          key=lambda t: (t.exit_at, _key_of(t)))   # type: ignore[arg-type,return-value]

    def state_for(self, trade: ShadowTrade) -> ShadowExitState:
        """The live, mutable memory of an open trade. :func:`exit_decision` updates it in place and
        :meth:`step` stores it. An unknown trade gets a fresh one."""
        with self._lock:
            return self._states.setdefault(_key_of(trade), ShadowExitState())

    # ------------------------------------------------------------------ writers
    def open_for(self, fire: Fire, *, contract: str, ask: float, at: dt.datetime,
                 blocked_by: str | None, stale_quotes: bool = False) -> ShadowTrade | None:
        """Open the shadow trade for ``fire`` at ``ask``. ``None`` if its key already exists.

        The key is (strategy, side, bar end): a restart, or the same fire seen twice, never opens a
        second trade. ``blocked_by`` names the rule that would have stopped a real order (R16, R17,
        the one-position limit, the fire cap) or ``None``; it never stops a shadow trade.
        ``stale_quotes`` flags an entry quote that was not fresh. A price that is not a number over
        zero opens nothing (``None`` too, and a warning). A contract that is not the instrument the fire
        buys (a put for a call fire, or a symbol that is not an OCC symbol) opens nothing either: the
        book grades the contract it is handed into the evidence of the side it is handed, and trusting
        the caller to have paired them would grade the wrong instrument without an error. A naive
        timestamp is an error.
        """
        _require_aware(at, "at")
        _require_aware(fire.bar_end, "the fire's bar end")
        key = _key(fire.strategy_id, fire.side, fire.bar_end)
        with self._lock:
            if key in self._trades:
                return None
            if not _finite(ask) or ask <= 0 or not contract:
                log.warning("shadow book: %s %s was not opened at ask %r on %r", fire.strategy_id,
                            fire.side, ask, contract)
                return None
            wrong = _not_this_side(fire.side, contract)
            if wrong is not None:
                log.warning("shadow book: %s %s was not opened: %r %s, so it is not what this fire buys",
                            fire.strategy_id, fire.side, contract, wrong)
                return None
            trade = ShadowTrade(
                strategy_id=fire.strategy_id, side=fire.side, bar_end=fire.bar_end, contract=contract,
                entry_at=at, entry_ask=float(ask), would_be_blocked_by=blocked_by,
                stale_quotes=bool(stale_quotes))
            state = ShadowExitState(last_seen_at=at)
            self._trades[key] = trade
            self._states[key] = state
            self._written[key] = state.material()
            self._append("open", trade, state)
            return trade

    def step(self, *, at: dt.datetime,
             decide: Callable[[ShadowTrade, dt.datetime], tuple[str, float] | None]
             ) -> list[ShadowTrade]:
        """Ask ``decide(trade, at)`` about every open trade; close those it answers ``(reason, bid)``.

        Exits run before entries in a cycle, so a trade is not asked about at or before the instant it
        was bought. ``pnl_dollars`` per contract is ``(exit_bid - entry_ask) * 100 - fees`` with the
        simulator's fee model (:func:`_fees`). A ``decide`` that raises or answers something that is not
        a sale leaves the trade open and flags it: it never escapes into the trading loop. A trade
        closed on a later market date than it opened is flagged (nothing here is carried overnight).
        Returns the trades closed by this call.
        """
        _require_aware(at, "at")
        closed: list[ShadowTrade] = []
        with self._lock:
            for trade in self.open_trades():
                if at <= trade.entry_at:
                    continue
                key = _key_of(trade)
                state = self.state_for(trade)
                try:
                    verdict = decide(trade, at)
                except Exception:
                    log.exception("shadow exit decision failed for %s %s; the trade stays open",
                                  trade.strategy_id, trade.side)
                    state.mark_stale("the exit decision raised an error")
                    self._persist_if_changed(key, trade, state)
                    continue
                if verdict is None:
                    self._persist_if_changed(key, trade, state)
                    continue
                parsed = _parse_verdict(verdict)
                if parsed is None:
                    log.error("shadow exit decision for %s %s was not (reason, bid): %r",
                              trade.strategy_id, trade.side, verdict)
                    state.mark_stale("the exit decision returned something that is not a sale")
                    self._persist_if_changed(key, trade, state)
                    continue
                reason, bid = parsed
                overnight = market_date(at) != market_date(trade.entry_at)
                pnl = (bid - trade.entry_ask) * 100.0 - _fees(bid, at)
                done = replace(
                    trade, exit_at=at, exit_bid=bid, exit_reason=reason, pnl_dollars=pnl,
                    stale_quotes=trade.stale_quotes or state.saw_stale or overnight)
                self._trades[key] = done
                self._states.pop(key, None)
                self._written.pop(key, None)
                self._append("close", done, None)
                closed.append(done)
        return closed


# ------------------------------------------------------------------------- the real exit ladder
@dataclass(frozen=True)
class ExitContext:
    """What the engine knows that a shadow trade's quote does not. Every field defaults to unknown.

    * ``quote_age_s`` -- ``snapshot.quote_age_for(quote, unstamped_scope="whole_book")``, exactly as
      ``_run_exits`` computes it. Left out, the quote's own venue stamp (``measured_age_s``) is used,
      and a quote with neither is of unknown age, which counts as stale.
    * ``spot``, ``sigma_1m``, ``sigma_1m_samples`` -- ``snapshot.spot`` and ``engine._minute_sigma
      .sigma_1m()``: they size the trailing stop. Left out the trail freezes ("freeze, never guess").
    * ``trend`` -- ``engine.spot_trail.trend(at)``: it only ever extends a hold already past
      ``max_hold_hours``. Left out there is no extension and the hour is a hard limit.
    * ``closes`` -- the closed 1-minute closes ``(bar_ts, close)``, oldest first, that
      ``Engine._trend_closes`` reads. Left out the chart-reading exit has no chart and sells nothing.
    """

    quote_age_s: float | None = None
    spot: float | None = None
    sigma_1m: float | None = None
    sigma_1m_samples: int = 0
    trend: float | None = None
    closes: Sequence[tuple[dt.datetime, float]] = ()


def exit_rules_from_config(config: Mapping[str, Any] | ExitRules) -> ExitRules:
    """The ``ExitRules`` the engine runs on, from the same config keys ``app.build`` reads.

    ``app.build`` builds ``Engine.exit_rules`` inline from the post-overlay config; this is the same
    list of keys and coercions (``test_the_shadow_rules_were_built_from_different_keys_than_the_engine``
    parses ``app.py`` and fails if they drift). A missing key raises ``KeyError``: the engine would not
    boot on it, and a default is not what the engine runs on. An ``ExitRules`` is returned as given, so
    a caller that has the engine's own object (``engine.exit_rules``) can pass that.
    """
    if isinstance(config, ExitRules):
        return config
    return ExitRules(
        expiry_close_before_end_min=float(config["expiry_close_before_end_min"]),
        cycle_seconds=float(config["cycle_seconds"]),
        trailing_enabled=bool(config["exit_trailing_enabled"]),
        quick_profit_enabled=bool(config["quick_profit_enabled"]),
        quick_profit_dollars=float(config["quick_profit_dollars"]),
        quick_profit_fraction=float(config["quick_profit_fraction"]),
        max_hold_hours=float(config["max_hold_hours"]),
        stop_fraction=float(config["stop_fraction"]),
        loser_cut_enabled=bool(config["loser_cut_enabled"]),
        loser_cut_minutes=float(config["loser_cut_minutes"]),
        loser_cut_reach_dollars=float(config["loser_cut_reach_dollars"]),
        giveback_enabled=bool(config["giveback_enabled"]),
        giveback_gate_dollars=float(config["giveback_gate_dollars"]),
        giveback_fraction=float(config["giveback_fraction"]),
        trend_mode=str(config["exit_trend_mode"]),
        macd_rsi_exit_enabled=(config.get("macd_rsi_enabled") is True
                               and config.get("macd_rsi_indicator_exit_enabled") is True),
        first_concession_ticks=int(config["exit_first_concession_ticks"]),
        retry_max_in_cycle=int(config["exit_retry_max_in_cycle"]))


def _quote_age(quote: Any, at: dt.datetime, context: ExitContext) -> float | None:
    """The age of ``quote`` at ``at`` in seconds, or ``None`` when it is unknown (counts as stale)."""
    if context.quote_age_s is not None:
        return float(context.quote_age_s) if _finite(context.quote_age_s) else None
    measured = getattr(quote, "measured_age_s", None)
    age = measured(at) if callable(measured) else None
    return float(age) if _finite(age) else None


def _unusable(quote: Any, age: float | None, rules: ExitRules, contract: str) -> str | None:
    """Why ``quote`` cannot be traded against this cycle, or ``None`` when it can."""
    if quote is None:
        return "no quote for the contract this cycle"
    if _occ(getattr(quote, "occ_symbol", None)) != _occ(contract):
        return "the quote is for another contract"
    bid, mid = getattr(quote, "bid", None), getattr(quote, "mid", None)
    if not _finite(bid) or bid <= 0 or not _finite(mid) or getattr(quote, "expiry", None) is None:
        return "the quote is one-sided, crossed or unreadable"
    if age is None or age < 0:
        return "the quote's age is unknown"
    if age > rules.trail_max_quote_age_s:
        return (f"the quote is {age:.0f} s old (the exit stage's limit is "
                f"{rules.trail_max_quote_age_s:.0f} s)")
    return None


def _trail_step(state: ShadowExitState, trade: ShadowTrade, rules: ExitRules, *, at: dt.datetime,
                quote: Any, mark: float | None, sellable: float | None, age: float | None,
                context: ExitContext) -> tuple[float | None, bool]:
    """This cycle's trailing stop and whether it was freshly sized: ``Engine._trail_step`` for a shadow.

    The same three pure functions in the same order (``update_high_water_mark``, ``trail_distance``,
    ``desired_stop``) with the same freeze-never-guess contract; the state is the trade's, not the
    engine's per-contract dictionaries. The engine's "opened before this process started" exclusion is
    not applied: the shadow keeps its own state on disk, and a trade that lived across a restart is
    flagged instead.
    """
    if not rules.trailing_enabled:
        return None, False
    if not (sellable is not None and math.isfinite(sellable) and sellable > 0):
        return state.trail_last_stop, False
    prior_hwm = state.trail_hwm if state.trail_hwm is not None else trade.entry_ask
    prev = state.trail_prev
    hwm = update_high_water_mark(
        prior_hwm=prior_hwm, entry_price=trade.entry_ask,
        previous=None if prev is None else (prev[0], prev[1]), current=(at, sellable),
        previous_quote_age_s=None if prev is None else prev[2], current_quote_age_s=age, rules=rules)
    state.trail_hwm = hwm
    state.trail_prev = (at, sellable, age)
    abs_delta = getattr(quote, "delta", None)
    spread = getattr(quote, "spread", None)
    distance = trail_distance(
        abs_delta=None if abs_delta is None else abs(abs_delta), spot=context.spot,
        sigma_1m=context.sigma_1m, sigma_1m_sample_count=context.sigma_1m_samples, spread=spread,
        mid=mark, hwm=hwm, quote_age_s=age, one_sided=spread is None, rules=rules)
    desired = desired_stop(
        hwm=hwm, entry_price=trade.entry_ask, base_stop=trade.entry_ask * (1.0 - rules.stop_fraction),
        last_confirmed_stop=state.trail_last_stop, distance=distance)
    if desired is not None:
        state.trail_last_stop = desired
    return state.trail_last_stop, distance is not None


def exit_decision(trade: ShadowTrade, *, quote: Any, at: dt.datetime, config: Mapping[str, Any] | ExitRules,
                  state: ShadowExitState, context: ExitContext | None = None
                  ) -> tuple[str, float] | None:
    """The real ``should_exit``, fed as ``Engine._run_exits`` feeds it. ``(reason, exit_bid)`` or ``None``.

    ``quote`` is the contract's ``OptionQuote`` from this cycle's chain (or ``None``), ``config`` the
    bot's post-overlay config (or the engine's own ``ExitRules``), ``state`` the trade's memory from
    :meth:`ShadowBook.state_for` (updated in place), ``context`` what the engine knows that the quote
    does not (:class:`ExitContext`).

    A quote that is missing, one-sided, crossed, of unknown age, older than the exit stage's limit or
    for another contract than the trade's never exits the trade this cycle; the trade is flagged and,
    when it later closes, its ``stale_quotes`` is True. A gap of more than ``OBSERVATION_GAP_S`` since
    the last look flags it too. On a usable quote the sale, if the ladder wants one, is at the PRINTED
    bid. Raises ``ValueError`` for a naive ``at`` and ``KeyError`` for a config missing a key;
    :meth:`ShadowBook.step` catches both.
    """
    _require_aware(at, "at")
    ctx = context or ExitContext()
    rules = exit_rules_from_config(config)
    if state.last_seen_at is not None:
        gap = (at - state.last_seen_at).total_seconds()
        if gap > OBSERVATION_GAP_S:
            state.mark_stale(f"{gap:.0f} s passed with no reading (limit {OBSERVATION_GAP_S:.0f} s)")
    state.last_seen_at = at
    age = _quote_age(quote, at, ctx)
    why = _unusable(quote, age, rules, trade.contract)
    if why is not None:
        state.mark_stale(why)
        return None
    try:
        rules = event_aware_rules(at, rules)
    except Exception:
        log.exception("release-aware flatten lookup failed; the normal flatten lead applies")
    mark = quote.mid
    sellable = sellable_mark(mark, quote)
    printed_bid = quote.bid
    trail_stop, trail_sized = _trail_step(state, trade, rules, at=at, quote=quote, mark=mark,
                                          sellable=sellable, age=age, context=ctx)
    giveback = None
    if rules.giveback_enabled and trade.entry_ask > 0.0:
        state.giveback, giveback = giveback_step(
            state.giveback, price_paid=trade.entry_ask, opened_at=trade.entry_at, now=at,
            sellable=sellable, printed_bid=printed_bid, quote_age_s=age,
            gate_dollars=rules.giveback_gate_dollars, fraction=rules.giveback_fraction,
            process_started_at=trade.entry_at, rules=rules)
    peak_bid = None
    if rules.loser_cut_enabled:
        state.loser = observe_peak(state.loser or fresh_state(trade.entry_at), now=at, bid=printed_bid,
                                   age_s=age, max_age_s=rules.trail_max_quote_age_s)
        peak_bid = state.loser.peak if state.loser.established else None
    trend_verdict = None
    if rules.trend_mode != "off":
        closes = list(ctx.closes)
        trend_verdict = (donchian_trend_verdict(occ_symbol=trade.contract, closes=closes,
                                                opened_at=trade.entry_at, rules=rules)
                         if closes else TrendVerdict(False, reason="no chart to read: no closed "
                                                                   "1-minute bars were supplied"))
    decision = should_exit(
        now=at, entry_price=trade.entry_ask, mark=mark, sellable=sellable, occ_symbol=trade.contract,
        trend=ctx.trend, opened_at=trade.entry_at, expiry=quote.expiry, theta=getattr(quote, "theta", None),
        trail_stop=trail_stop, trail_sized_this_cycle=trail_sized, quote_age_s=age,
        printed_bid=printed_bid, peak_bid=peak_bid, giveback=giveback, trend_verdict=trend_verdict,
        macd_rsi_exit=None, rules=rules)
    if not decision.should_close:
        return None
    return str(decision.reason), float(printed_bid)
