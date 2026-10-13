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


# ------------------------------------------------------------------------- F5
def test_a_new_arm_inherited_the_old_arms_sample_count(ledger):
    """The reproduction: six lots of history from the old arms, and TP8 -- which has written
    nothing -- read six lots, six windows and a mean of exactly zero."""
    _six_old_lots(ledger)
    _body, arms = _served(ledger)
    assert arms["HOLD60"]["lots"] == 6 and arms["HOLD60"]["independent_windows"] == 6
    tp8 = arms["TP8"]
    assert tp8["verdict"] == "NO_DATA", tp8
    assert tp8["lots"] == 0 and tp8["independent_windows"] == 0 and tp8["trading_days"] == 0
    assert tp8["mean_diff_s1"] is None and tp8["mean_diff_s0"] is None
    assert tp8["since"] is None
    assert (tp8["better_s1"], tp8["worse_s1"], tp8["same_s1"]) == (0, 0, 0)


def test_an_arm_was_graded_from_a_lot_before_its_own_first_row(ledger):
    """The counter-case: once TP8 writes its first row it IS graded -- from that lot on, and
    never from the earlier ones. On the lot after it, where it wrote nothing, it is a
    zero (it was running and did not fire)."""
    lots = _six_old_lots(ledger)
    fire(ledger, lots[2], et(9, 47, 23), "TP8", signal=et(10, 30, 23), bid=1.09,
         nxt_at=et(10, 31, 23), nxt_bid=1.10, sold=et(11, 47, 23))
    fire(ledger, lots[5], et(9, 47, 28), "TP8", signal=et(10, 30, 28), bid=1.09,
         nxt_at=et(10, 31, 28), nxt_bid=1.10, sold=et(11, 47, 28))
    _body, arms = _served(ledger)
    tp8 = arms["TP8"]
    # Lots 2 and 5 (its rows) and lots 3 and 4 (opened after its FIRST row, no row: it was
    # running and did not fire, so a zero). Lots 0 and 1 are not graded for it, however many
    # lots the old arms have.
    assert tp8["lots"] == 4, tp8
    assert tp8["fired"] == 2
    assert tp8["independent_windows"] == 4 and tp8["trading_days"] == 4
    assert tp8["since"].startswith("2026-09-23T10:30")
    assert tp8["verdict"] == "INSUFFICIENT"
    assert arms["HOLD60"]["lots"] == 6, "an arm's own history was changed by another arm"


def test_the_page_drew_a_sample_of_zeros_for_an_arm_with_no_row(tmp_path, ledger):
    """The page says NO DATA YET for the arm and the first-row date under one that has one."""
    from tests.page_harness import js, run_page

    lots = _six_old_lots(ledger)
    fire(ledger, lots[5], et(9, 47, 28), "TP8", signal=et(10, 30, 28), bid=1.09,
         nxt_at=et(10, 31, 28), nxt_bid=1.10, sold=et(11, 47, 28))
    body, _arms = _served(ledger)
    out = run_page(f"""
      renderExitArms({js(body)});
      __out={{rows:__els['exitarms'].innerHTML}};
    """, tmp_path=tmp_path)
    assert "NO DATA YET" in out["rows"], "an arm with no row was drawn as a sample"
    assert "graded from" in out["rows"], "the arm's own first row was not shown"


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


def test_an_unobservable_arm_was_written_and_served_by_the_live_shadow(tmp_path, ledger):
    """Behavioural, through the engine's real writer and the reader: a lot whose bid walks to
    +$30 -- past every offline arm's trigger -- writes rows for the live arms only, and the
    panel lists the live arms only."""
    from tests.test_exit_arms_engine import D0, Rig, _at

    rig = Rig(tmp_path)
    rig.buy(1.00, D0, "lot")
    for minute, bid in enumerate([1.03, 1.09, 1.17, 1.28, 1.31, 1.20], start=1):
        rig.cycle(_at(minute), bid)
    written = {r.rule for r in rig.verdicts()}
    assert written <= set(ARMS), sorted(written - set(ARMS))
    assert "TP8" in written
    assert not written & set(OFFLINE_ARMS)

    _body, arms = _served(ledger)
    assert set(arms) == set(ARMS)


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
