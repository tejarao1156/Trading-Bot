"""QUICK-PROFIT-2, F5 and F6: the shadow arms and what they are allowed to claim.

F5. The reader took the earliest row of ANY arm as every arm's start, so an arm added later read
every earlier lot as "compared, no difference" and reached the sample floor on a history of
zeros it never evaluated: the reviewers read TP8, TP15, TP25 and LK12_6 at ten lots and six
windows with a mean of 0.00 on arms that had never run a cycle.

F6. Arms are evaluated only while the lot is in the book, and with the tier on the live exit
sells at +$12. A take-profit above +$12, or a lock armed at +$12, can never fire in the live
shadow and would read "no difference" for ever.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import pytest

from tbot.config import DEFAULTS
from tbot.risk.exit_arms import ALL_ARMS, ARMS, KIND_LOCK, KIND_TAKE_PROFIT, OFFLINE_ARMS
from tests.postmortem_wiring_support import client
from tests.ui2b_ledger import et, fire, trip


@pytest.fixture()
def ledger(tmp_path):
    from tbot.storage.db import connect, migrate
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _served(ledger):
    body = client(ledger, config={"exit_arms_enabled": True}).get("/api/exit_arms").json()
    return body, {a["arm"]: a for a in body["arms"]}


def _six_old_lots(ledger):
    """Six real lots on six different days, HOLD60 firing on every one: the old arms' history."""
    lots = []
    for i, day in enumerate((21, 22, 23, 24, 25, 28)):
        occ = trip(ledger, i, bought=et(9, 47, day), sold=et(11, 47, day), sell=0.80)
        fire(ledger, occ, et(9, 47, day), "HOLD60", signal=et(10, 47, day), bid=0.95,
             nxt_at=et(10, 48, day), nxt_bid=0.94, sold=et(11, 47, day))
        lots.append(occ)
    return lots


# ------------------------------------------------------------------------- F6
def test_an_arm_the_live_exit_always_preempted_read_as_no_difference():
    """Registry level. With the shipped tier on, the live ladder sells a lot at +$12. An arm in
    the LIVE shadow must be one that can fire below that: a take-profit under the tier, and no
    lock (armed at +$12, sold only after a fall -- by then the live exit has sold the lot). What
    is above it is OFFLINE, and the two sets are exactly complementary."""
    tier = DEFAULTS["quick_profit_dollars"]
    assert DEFAULTS["quick_profit_enabled"] is True
    for name, spec in ARMS.items():
        assert spec.kind != KIND_LOCK, f"{name} is armed at the tier and cannot fire live"
        if spec.kind == KIND_TAKE_PROFIT:
            assert spec.param < tier, f"{name} triggers at +${spec.param:g}, past the live tier"
    for name, spec in OFFLINE_ARMS.items():
        assert (spec.kind == KIND_LOCK
                or (spec.kind == KIND_TAKE_PROFIT and spec.param >= tier)), (
            f"{name} could fire in the live shadow; it does not belong offline")
    assert not set(ARMS) & set(OFFLINE_ARMS)
    assert set(ALL_ARMS) == set(ARMS) | set(OFFLINE_ARMS)


def test_the_offline_arms_were_lost_to_the_replay_that_exists_to_study_them():
    """The other half of "evaluated offline": the replay script still walks all eight arms, so
    removing three from the live registry did not remove them from the study."""
    import importlib.util
    import sys
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "scripts" / "replay_exit_arms.py"
    spec = importlib.util.spec_from_file_location("replay_exit_arms_f6", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    assert mod.ALL_ARMS is ALL_ARMS or dict(mod.ALL_ARMS) == dict(ALL_ARMS)
    assert set(OFFLINE_ARMS) <= set(mod.ALL_ARMS)
