"""Matched random controls for a rule's lots (LEARNING-LOOP T1.5, register R2c-S3).

A rule that makes money in a replay may only have been long a rising tape. A control answers "what
would a random entry near this one have made, managed the same way?":

* For every lot a rule opens, 24 **control lots** are drawn at random observations in
  ``[entry, entry + 30 minutes]`` (only instants the recorded book has an observation for, inside
  the session), and every one is managed by the rule's own picker and exit.
* **Arm S** buys the rule's own side. **Arm R** buys a random side. The comparison of the rule's
  lot with arm S says whether the timing of the entry added anything; with arm R, whether the
  side did.
* The draw is **seeded by the rule version, the session date and the lot number** through
  SHA-256, never Python's per-process ``hash``: the same inputs give the same control lots on
  any machine and in any run (``tests/test_rule_controls.py``).
* Controls are not rules. They are never counted as a trial, they place no virtual order that the
  risk engine sees, they get no exit-value record and they are left out of the close-mark test.
  They are marked on every session the rule is exposed, like the rule's own lots, so the paired
  score is **per exposure session**: the rule's net on its lots minus the average net of each
  lot's own controls.
* A control that never fills (no two-sided market at the next observation, no displayed size, no
  contract in the picker's band) is not a loss and not a zero: it is not in the average. A lot
  with no filled control is left out of the pairing and counted as unpaired.

The pairing arithmetic is here and pure; the controls are run by ``replay.replay_session``.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

__all__ = [
    "ARMS", "ARM_R", "ARM_S", "CONTROLS_PER_ARM", "WINDOW", "ControlEntry", "candidate_times",
    "draw", "pair_session", "seed_for",
]

ARM_S = "S"
ARM_R = "R"
ARMS = (ARM_S, ARM_R)
CONTROLS_PER_ARM = 24
"""Control lots per rule lot, per arm (plan T1.5: 24)."""
WINDOW = dt.timedelta(minutes=30)
"""How long after a rule's entry a control may be entered."""


def seed_for(rule_key: str, session: dt.date, lot_no: int) -> int:
    """The seed of one lot's draw: SHA-256 of the rule version, the session date, the lot number."""
    text = f"{rule_key}|{session.isoformat()}|{int(lot_no)}"
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")


@dataclass(frozen=True)
class ControlEntry:
    """One control lot to be entered: which arm, the decision instant, and the side.

    ``bet`` is ``None`` for arm S (it takes the rule's own side when it is decided) and ``up`` or
    ``down`` for arm R (drawn here, so the draw does not depend on the order things run in).
    """

    arm: str
    index: int
    at: dt.datetime
    bet: str | None


def candidate_times(observation_times: Sequence[dt.datetime], entry_at: dt.datetime,
                    session_close: dt.datetime) -> list[dt.datetime]:
    """The observation instants a control of a lot entered at ``entry_at`` may be decided on.

    From the entry itself to 30 minutes after it, never past the session's close, only instants
    that exist in the recorded book (a minute with no observation is not a minute).
    """
    end = min(entry_at + WINDOW, session_close)
    return [t for t in observation_times if entry_at <= t <= end]


def draw(rule_key: str, session: dt.date, lot_no: int, times: Sequence[dt.datetime]
         ) -> list[ControlEntry]:
    """The control entries of one lot: 24 per arm, at observations drawn with replacement.

    ``times`` is :func:`candidate_times`. An empty list gives no controls (the lot is then
    unpaired), never a control at an invented instant.
    """
    if not times:
        return []
    rng = random.Random(seed_for(rule_key, session, lot_no))
    out: list[ControlEntry] = []
    for arm in ARMS:
        picks = sorted(rng.choices(list(times), k=CONTROLS_PER_ARM))
        sides = [rng.choice(("up", "down")) for _ in range(CONTROLS_PER_ARM)]
        for index, (at, side) in enumerate(zip(picks, sides, strict=True)):
            out.append(ControlEntry(arm=arm, index=index, at=at,
                                    bet=side if arm == ARM_R else None))
    return out


def pair_session(rule_net_by_lot: Mapping[int, float],
                 control_nets: Sequence[tuple[str, int, float]]) -> dict[str, dict]:
    """The paired score of one exposure session, per arm.

    ``rule_net_by_lot``: the rule's contribution of each of its (counted) lots this session.
    ``control_nets``: ``(arm, parent lot number, contribution)`` of each filled control lot this
    session. For each arm: the rule lots that have at least one filled control of that arm are
    paired; their rule contribution minus the mean contribution of their own controls, summed,
    is ``paired``. Lots with no filled control are counted in ``unpaired`` and left out.
    """
    result: dict[str, dict] = {}
    for arm in ARMS:
        by_parent: dict[int, list[float]] = {}
        for a, parent, amount in control_nets:
            if a == arm:
                by_parent.setdefault(parent, []).append(amount)
        rule_part = control_part = 0.0
        paired = 0
        filled = 0
        for lot_no, net in sorted(rule_net_by_lot.items()):
            amounts = by_parent.get(lot_no)
            if not amounts:
                continue
            paired += 1
            filled += len(amounts)
            rule_part += net
            control_part += sum(amounts) / len(amounts)
        result[arm] = {
            "lots_paired": paired, "lots_unpaired": len(rule_net_by_lot) - paired,
            "controls_filled": filled, "rule_net": rule_part, "control_net": control_part,
            "paired": rule_part - control_part}
    return result
