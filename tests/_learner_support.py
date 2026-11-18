"""A synthetic loop database for the learner's tests (LEARNING-LOOP T3.3, 17 Nov 2026).

Builds, under the caller's ``tmp_path``, a rule registry holding real validated rules and a loop
database holding fabricated closed lots (one contract a lot) whose P&L depends on a chosen reading
at entry. Nothing here touches ``~/.trading-bot`` and nothing replays: the learner reads only
``rule_loop.sqlite3``, so the lots are written straight into it.
"""
from __future__ import annotations

import datetime as dt
import json
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from tbot.market_calendar import ET, is_trading_day, session_for
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import store
from tbot.shadow_learning.rules.research import learner, loop_db
from tests._rule_loop_support import real_dead_families, write_trials
from tests._rule_replay_support import make_frozen, make_rule

TIER = "webull_chain"
REGISTERED = dt.datetime(2026, 8, 20, 20, 0, tzinfo=ET)
NOW = dt.datetime(2026, 12, 3, 18, 0, tzinfo=ET)
"""The evening the monthly step runs: after the last fabricated session."""
IVS = (0.40, 0.50, 0.60, 0.80, 1.00)
"""The implied volatilities the lots carry by default, unrelated to their P&L."""
REAL = object()
"""``World.run(dead=REAL)``: use the real-format dead-family list (``None`` means none was given)."""
DELTAS = (0.12, 0.18, 0.24, 0.28, 0.34, 0.40, 0.46, 0.52, 0.58, 0.64)
"""The deltas the lots carry, round-robin: four of ten sit at or below 0.30."""


def trading_days(first: dt.date, count: int) -> list[dt.date]:
    out, day = [], first
    while len(out) < count:
        if is_trading_day(day):
            out.append(day)
        day += dt.timedelta(days=1)
    return out


@dataclass
class World:
    """A registry and a loop database in one temporary folder."""

    root: Path
    rules_root: Path = field(init=False)
    out_dir: Path = field(init=False)
    trials: Path = field(init=False)
    parents: dict[str, sc.Rule] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.out_dir = self.root / "out"
        self.rules_root = self.out_dir / "rules"
        self.trials = write_trials(self.root, 3)
        self.conn = loop_db.open_db(self.out_dir)
        self._lot_no: dict[str, int] = {}

    def register(self, seed: str = "long_term@one_a_day", **blocks) -> sc.Rule:
        rule = make_rule(seed, make_frozen(), **blocks)
        done = store.register(self.rules_root, rule, trials_json=self.trials, now=REGISTERED)
        assert isinstance(done, store.Registration), getattr(done, "reason", done)
        self.parents[rule.rule_id] = rule
        return rule

    def registry(self) -> list[sc.Rule]:
        return [item.rule for item in store.registered_rules(self.rules_root)]

    def sessions(self, days: Sequence[dt.date]) -> None:
        """A recorded, judged session row for each day, its cutoff five minutes after the close."""
        rows = []
        for day in days:
            cutoff = session_for(day).close + dt.timedelta(minutes=5)
            rows.append({"session_date": day.isoformat(), "tier": TIER, "recorded": 1,
                         "judged": 1, "coverage": 0.97, "reason": None,
                         "frozen_input_hash": "x", "not_point_in_time": 0, "realised_vol": 0.4,
                         "close_price": 380.0,
                         "notes_json": json.dumps({"cutoff_utc": loop_db.utc_iso(cutoff)})})
        with loop_db.transaction(self.conn):
            loop_db.insert_rows(self.conn, "session", rows)

    def lots(self, rule: sc.Rule, days: Sequence[dt.date], *, per_day: int,
             pnl: Callable[[int, float, dt.date, random.Random], float],
             hold_days: int = 0, seed: int = 1, counted: int = 1, basis: str = "recorded",
             iv: Callable[[random.Random], float | None] | None = None,
             dte: Callable[[int, random.Random], int] | None = None,
             cost: Callable[[random.Random], float] | None = None,
             gap_minutes: int = 10) -> None:
        """Closed lots for ``rule``: ``per_day`` a session, the entry delta cycling through
        :data:`DELTAS`. ``pnl(index, delta, day, rng)`` is the lot's whole net. A lot closes
        ``hold_days`` trading days after it opened (0 = the same session, an hour later)."""
        rng = random.Random(seed)
        lot_rows, value_rows = [], []
        every = list(trading_days(days[0], len(days) + hold_days + 5))
        for day in days:
            for k in range(per_day):
                no = self._lot_no.get(rule.rule_id, 0) + 1
                self._lot_no[rule.rule_id] = no
                delta = DELTAS[(no - 1) % len(DELTAS)]
                opened = session_for(day).open + dt.timedelta(minutes=20 + gap_minutes * k)
                if hold_days:
                    close_day = every[every.index(day) + hold_days]
                    closed = session_for(close_day).open + dt.timedelta(minutes=60 + gap_minutes * k)
                else:
                    close_day = day
                    closed = opened + dt.timedelta(minutes=60)
                entry = round(rng.uniform(2.0, 9.0), 2) if cost is None else cost(rng) / 100.0
                days_out = rng.randint(14, 60) if dte is None else dte(no, rng)
                reading_iv = rng.choice(IVS) if iv is None else iv(rng)
                expiry = day + dt.timedelta(days=days_out)
                net = pnl(no, delta, day, rng)
                lot_rows.append({
                    "rule_id": rule.rule_id, "version": rule.version, "tier": TIER,
                    "session_date": close_day.isoformat(), "lot_no": no,
                    "rule_hash": rule.rule_hash, "kind": "rule", "occ": f"TSLA{no}",
                    "opt_right": "C", "strike": 400.0, "expiry": expiry.isoformat(),
                    "opened_at": loop_db.utc_iso(opened), "opened_session": day.isoformat(),
                    "entry_ask": entry, "buy_fees": 0.65, "status": "closed", "counted": counted,
                    "contribution": net, "net_so_far": net,
                    "closed_at": loop_db.utc_iso(closed), "exit_bid": entry + net / 100.0,
                    "exit_reason": "target" if net > 0 else "stop", "exit_detail": None,
                    "sell_fees": 0.65, "price_basis": basis, "pnl": net})
                reading = {"t": opened.isoformat(), "bid": entry, "delta": delta,
                           "iv": reading_iv, "gain": 0.0}
                value_rows.append({
                    "rule_id": rule.rule_id, "version": rule.version, "tier": TIER, "lot_no": no,
                    "session_date": day.isoformat(), "phase": "held", "n_points": 1, "n_seen": 1,
                    "truncated": 0, "best_json": json.dumps({"gain": max(net, 0.0)}),
                    "worst_json": None, "points_json": json.dumps([reading])})
        with loop_db.transaction(self.conn):
            loop_db.insert_rows(self.conn, "lot", lot_rows)
            loop_db.insert_rows(self.conn, "exit_value", value_rows)

    def run(self, *, now: dt.datetime = NOW, dead=REAL, retired: set[str] | None = None
            ) -> learner.LearnerOutcome:
        return learner.run_monthly(
            self.conn, out_dir=self.out_dir, rules_root=self.rules_root, trials_json=self.trials,
            registry=self.registry(), retired=retired or set(),
            dead_families=real_dead_families() if dead is REAL else dead, tier=TIER, now=now)

    def stage(self, rule: sc.Rule, stage: str, *, at: dt.datetime | None = None) -> None:
        """A stage row for ``rule``'s version, as the nightly's stage gates write one."""
        with loop_db.transaction(self.conn):
            loop_db.insert_rows(self.conn, "stage", [{
                "rule_id": rule.rule_id, "version": rule.version, "rule_hash": rule.rule_hash,
                "stage": stage, "entered_at": loop_db.utc_iso(at or REGISTERED),
                "reason": "a test"}])

    def state(self) -> dict:
        return json.loads(learner.state_path(self.out_dir).read_text())

    def close(self) -> None:
        self.conn.close()


def low_delta_loses(_i: int, delta: float, _day: dt.date, rng: random.Random) -> float:
    """A lot with an entry delta at or under 0.30 loses about $40; the others make about $20."""
    return (-40.0 if delta <= 0.30 else 20.0) + rng.gauss(0.0, 30.0)


def no_effect(_i: int, _delta: float, _day: dt.date, rng: random.Random) -> float:
    return rng.gauss(0.0, 30.0)


def sessions_from(first: dt.date, count: int) -> list[dt.date]:
    return trading_days(first, count)
