"""PROFIT-TURN: the decision stream the OLD ladder makes, as one hash.

Written to run, unchanged, against base_tsla 9e5245d (before the give-back rung existed) and
against the tree that adds it: it imports nothing but ``ExitRules`` and ``should_exit`` and passes
nothing the base does not know. ``tests/test_profit_turn.py`` compares the digest this prints on
base with the digest of the new tree under the rollback settings (give-back off, stop 0.50, loser
cut off): the equivalence the operator was promised, as a number a reviewer can recompute.

    python tests/profit_turn_paths.py            # prints the digest of THIS tree's old ladder

Two streams, hashed together: 1,000 seeded random bid paths (a random walk with a stale reading
now and then, from several entry times and premiums) and the eleven REAL recorded Webull round
trips (``tests/fixtures/exit_arms_eleven_paths.json``, 917 bid rows). Every row of every path is
decided until the first sale; the stream is ``reason|detail|urgency`` per row.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import random
from pathlib import Path

from tbot.risk.exits import ExitRules, should_exit

FIXTURE = Path(__file__).parent / "fixtures" / "exit_arms_eleven_paths.json"
OCC = "TSLA260925C00380000"
SEED = 20261013
RANDOM_PATHS = 1000

ET = dt.timezone(dt.timedelta(hours=-4))   # the fixed offset of EDT, on every date used here
"""Eastern daylight time, written as an offset so this file needs no zoneinfo and reads the same
under every tree. Every date it uses (24 Sep 2026) is inside daylight saving."""


def old_ladder_rules(**extra) -> ExitRules:
    """The ladder as it stood at 9e5245d, as the live build constructs it (QUICK-PROFIT: the $12
    tier on, a one-hour hold), with both config-derived defaults given so no configuration is read.
    ``extra`` is for the new tree's own keys; the base is called with none."""
    return ExitRules(
        expiry_close_before_end_min=30.0, cycle_seconds=60.0, quick_profit_enabled=True,
        quick_profit_dollars=12.0, max_hold_hours=1.0, stop_fraction=0.50,
        loser_cut_enabled=False, **extra)


def random_paths(n: int = RANDOM_PATHS, seed: int = SEED):
    """``(paid, opened_at, expiry, theta, [(minute, bid, ask, age_s)])`` per path, deterministic."""
    rng = random.Random(seed)
    starts = [dt.datetime(2026, 9, 24, 9, 45, tzinfo=ET), dt.datetime(2026, 9, 24, 11, 5, tzinfo=ET),
              dt.datetime(2026, 9, 24, 14, 20, tzinfo=ET), dt.datetime(2026, 9, 24, 15, 0, tzinfo=ET)]
    for _ in range(n):
        paid = round(rng.uniform(0.40, 4.00), 2)
        vol = rng.choice([0.004, 0.012, 0.03, 0.06, 0.10])
        drift = rng.choice([-0.012, -0.004, 0.0, 0.004])
        expiry = rng.choice([dt.date(2026, 9, 24), dt.date(2026, 9, 25), dt.date(2026, 10, 2)])
        theta = rng.choice([None, -0.02 * paid, -0.30 * paid, -1.1 * paid])
        opened_at = rng.choice(starts)
        bid = paid
        rows = []
        for minute in range(1, rng.randint(6, 150) + 1):
            bid = max(0.01, round(bid * (1.0 + drift + rng.gauss(0.0, vol)), 2))
            age = rng.choice([4.0, 4.0, 4.0, 4.0, 4.0, 4.0, 12.0, 45.0, None])
            ask = round(bid + rng.choice([0.01, 0.02, 0.04]), 2)
            rows.append((minute, bid, ask, age))
        yield paid, opened_at, expiry, theta, rows


def recorded_paths():
    """The eleven real lots: ``(lot_id, occ, expiry, entry_at, entry_price, [(at, bid, ask, age)])``."""
    doc = json.loads(FIXTURE.read_text())
    for lot in doc["lots"]:
        occ = lot["occ"]
        expiry = dt.date(2000 + int(occ[4:6]), int(occ[6:8]), int(occ[8:10]))
        obs = [(dt.datetime.fromisoformat(a), b, k, g) for a, b, k, g in lot["obs"]]
        yield (lot["lot_id"], occ, expiry, dt.datetime.fromisoformat(lot["entry_at"]),
               lot["entry_price"], obs)


def decide(rules, *, at, opened_at, paid, expiry, occ, bid, ask, age, theta=None):
    """One row, exactly as ``tests/test_dyn_lite_equivalence._decide`` makes it."""
    mark = (bid + ask) / 2.0 if (bid is not None and ask is not None and ask >= bid) else bid
    return should_exit(now=at, entry_price=paid, mark=mark, opened_at=opened_at, expiry=expiry,
                       theta=theta, sellable=bid, quote_age_s=age, printed_bid=bid,
                       occ_symbol=occ, rules=rules)


def stream(rules) -> list[str]:
    """Every row's ``reason|detail|urgency`` until each path's first sale, random then recorded."""
    out: list[str] = []
    for paid, opened_at, expiry, theta, rows in random_paths():
        for minute, bid, ask, age in rows:
            d = decide(rules, at=opened_at + dt.timedelta(minutes=minute), opened_at=opened_at,
                       paid=paid, expiry=expiry, occ=OCC, bid=bid, ask=ask, age=age, theta=theta)
            out.append(f"{d.reason}|{d.detail}|{d.urgency}")
            if d.should_close:
                break
    for _lot, occ, expiry, entry_at, entry, obs in recorded_paths():
        for at, bid, ask, age in obs:
            d = decide(rules, at=at, opened_at=entry_at, paid=entry, expiry=expiry, occ=occ,
                       bid=bid, ask=ask, age=age)
            out.append(f"{d.reason}|{d.detail}|{d.urgency}")
            if d.should_close:
                break
    return out


def digest(rules) -> tuple[str, int]:
    """``(sha256 of the stream, the number of rows)``."""
    lines = stream(rules)
    return hashlib.sha256("\n".join(lines).encode()).hexdigest(), len(lines)


def arm_stream() -> list[str]:
    """Every D7P5 shadow-arm verdict (``status|fired|bid_at_signal``) on the same paths, until
    the arm's first fire: the evidence stream the live rung must not redefine."""
    from tbot.risk.exit_arms import ALL_ARMS, ArmLot, ArmObservation, evaluate_arm

    rules = ExitRules(expiry_close_before_end_min=30.0, cycle_seconds=60.0)
    started = dt.datetime(2026, 9, 1, 9, 0, tzinfo=ET)
    arm = ALL_ARMS["D7P5"]
    out: list[str] = []

    def walk(lot, rows):
        state = None
        for at, bid, age in rows:
            obs = ArmObservation(venue="webull", occ=lot.occ, at=at, sellable=bid,
                                 quote_age_s=age)
            step = evaluate_arm(arm, lot, obs, state, process_started_at=started, rules=rules)
            state = step.state
            out.append(f"{step.status}|{step.fired}|{step.bid_at_signal}")
            if step.fired:
                break

    for paid, opened_at, _expiry, _theta, rows in random_paths():
        lot = ArmLot(venue="webull", occ=OCC, right="C", opened_at=opened_at, price=paid)
        walk(lot, [(opened_at + dt.timedelta(minutes=m), b, g) for m, b, _a, g in rows])
    for _lot_id, occ, _expiry, entry_at, entry, obs in recorded_paths():
        lot = ArmLot(venue="webull", occ=occ, right=occ[-9:-8], opened_at=entry_at, price=entry)
        walk(lot, [(at, b, g) for at, b, _a, g in obs])
    return out


def arm_digest() -> tuple[str, int]:
    """``(sha256 of the D7P5 stream, the number of rows)``."""
    lines = arm_stream()
    return hashlib.sha256("\n".join(lines).encode()).hexdigest(), len(lines)


if __name__ == "__main__":
    sha, rows = digest(old_ladder_rules())
    print(f"{sha} {rows}")
    sha, rows = arm_digest()
    print(f"{sha} {rows}")
