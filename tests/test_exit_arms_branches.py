"""The exit-arms step's defensive branches (EA-2 review round).

``tests/test_exit_arms_engine.py`` drives whole days through ``_run_exits``. These
tests pin the branches that exist for the day something is odd -- an unreadable
bid, a ledger that refuses a write, a cycle over its budget, a second venue's row
sharing a key, a lot with no usable fill time -- each one named after the mistake
it prevents and each mutation-proven: reinstate the defect and the test fails.

They call ``Engine._exit_arms_step`` and ``_exit_arms_settle`` directly where the
branch is reached by an input ``_run_exits`` would never hand it (a NaN bid, a
negative quote age), exactly as ``_run_exits`` calls them.
"""
from __future__ import annotations

import datetime as dt
import math
from types import SimpleNamespace

import pytest

import tbot.engine as _engine_module
import tbot.storage.exit_shadow as shadow_module
from tbot.broker.base import Fill
from tbot.engine import Engine
from tbot.risk.exit_arms import ARMS, lot_net
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Lot, Portfolio, Position
from tbot.storage.exit_shadow import (
    INELIGIBLE_RESTART_REASON,
    load_exit_shadow,
    price_exit_shadow_verdict,
    record_exit_shadow_ineligible,
    record_exit_shadow_verdict,
)
from tests.test_exit_arms_engine import D0, MIN, OCC, Rig, _at, _buy

OCC2 = "TSLA261002P00340000"
GOOD_AGE = 0.0
MAX_AGE = ExitRules().trail_max_quote_age_s


def _hold(rig: Rig, minute: float, bid: float | None, age: float | None = GOOD_AGE, *,
          occ: str = OCC, spot: float | None = 335.0, close: bool = False,
          reason: str = "stop", at: dt.datetime | None = None, settle: bool = True):
    """One observation handed to the arm step exactly as ``_run_exits`` hands it."""
    now = at if at is not None else _at(minute)
    pos = rig.pf.positions[occ]
    decision = SimpleNamespace(should_close=close, reason=reason if close else None)
    rig.eng._exit_arms_step(pos, now=now, snapshot=SimpleNamespace(spot=spot),
                            sellable=bid, quote_age_s=age, decision=decision)
    if settle:
        rig.eng._exit_arms_settle(now, None)


def _run_until(rig: Rig, last_minute: int, bid: float = 0.92, *, occ: str = OCC) -> None:
    for m in range(0, last_minute + 1):
        _hold(rig, m, bid, occ=occ)


def _row(rig: Rig, rule: str, *, venue: str = "webull", opened: dt.datetime | None = None,
         occ: str = OCC):
    iso = (opened or _at(0)).isoformat()
    found = [r for r in load_exit_shadow(rig.conn, occ_symbol=occ)
             if r.rule == rule and r.venue == venue and r.opened_at == iso]
    assert len(found) <= 1, found
    return found[0] if found else None


def _sell(rig: Rig, at: dt.datetime, *, qty: int = 1, key: str = "sell") -> None:
    rig.pf.apply_fill(Fill(occ_symbol=OCC, quantity=-qty, price=0.88, fees=0.07,
                           filled_at=at, spread_at_fill=0.04, venue="webull"),
                      fill_key=key)


# =============================================================== which lots count
def _pos(*lots: Lot, venue: str | None = "webull") -> SimpleNamespace:
    return SimpleNamespace(occ_symbol=OCC, venue=venue, lots=tuple(lots))


def _graded(rig: Rig, pos) -> list:
    return Engine._arm_lots_of(rig.eng, pos)


def test_a_fill_with_no_venue_of_its_own_was_dropped_from_its_positions_grading(tmp_path):
    """A fill that never said where it executed is a fill the position's interlock
    accepted at the position's venue; the lot is graded under that venue."""
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    rig.pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=0.90, fees=0.05,
                           filled_at=_at(10), spread_at_fill=0.04, venue="unknown"),
                      fill_key="lot2")
    pos = rig.pf.positions[OCC]
    assert [lot.venue for lot in pos.lots] == ["webull", "unknown"]
    assert [(g.venue, g.opened_at) for g in _graded(rig, pos)] == [
        ("webull", _at(0)), ("webull", _at(10))]


def test_a_lots_own_venue_was_overruled_by_its_positions(tmp_path):
    rig = Rig(tmp_path)
    lot = Lot(1, 0.95, _at(0), "simulator")
    (g,) = _graded(rig, _pos(lot, venue="webull"))
    assert g.venue == "simulator"


@pytest.mark.parametrize("bad, why", [
    (Lot(1, 0.95, None, "webull"), "no fill time: unknown is not now"),
    (Lot(-1, 0.95, _at(0), "webull"), "a short lot"),
    (Lot(0, 0.95, _at(0), "webull"), "an empty lot"),
    (Lot(1, 0.0, _at(0), "webull"), "a zero price"),
    (Lot(1, -0.5, _at(0), "webull"), "a negative price"),
    (Lot(1, math.nan, _at(0), "webull"), "a NaN price"),
])
def test_a_lot_that_cannot_be_graded_was_graded(tmp_path, bad, why):
    rig = Rig(tmp_path)
    assert len(_graded(rig, _pos(Lot(1, 0.95, _at(5), "webull")))) == 1, "control"
    assert _graded(rig, _pos(bad)) == [], why
    # and it does not take its neighbour down with it
    assert len(_graded(rig, _pos(bad, Lot(1, 0.95, _at(5), "webull")))) == 1, why


def test_a_lot_with_no_venue_anywhere_was_graded(tmp_path):
    rig = Rig(tmp_path)
    assert _graded(rig, _pos(Lot(1, 0.95, _at(0), None), venue=None)) == []
    assert _graded(rig, _pos(Lot(1, 0.95, _at(0), "unknown"), venue="unknown")) == []


def test_two_fills_in_one_instant_replaced_the_first_lot(tmp_path):
    """The table's key cannot tell two fills of one venue and one instant apart, so
    they are one lot here and the FIRST is kept, price and size."""
    rig = Rig(tmp_path)
    first, second = Lot(2, 0.95, _at(0), "webull"), Lot(1, 0.80, _at(0), "webull")
    (g,) = _graded(rig, _pos(first, second))
    assert (g.price, g.qty) == (0.95, 2)


# ========================================================= pricing the next bid
def _fired_hold30(tmp_path, **kw) -> Rig:
    rig = Rig(tmp_path, **kw)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 30):
        _hold(rig, m, 0.92)
    _hold(rig, 30, 0.90)                     # HOLD30 fires here
    row = _row(rig, "HOLD30")
    assert row is not None and row.bid_at_signal == 0.90 and row.would_exit_price is None
    return rig


@pytest.mark.parametrize("bid, age", [
    (None, GOOD_AGE), (math.nan, GOOD_AGE), (math.inf, GOOD_AGE), (0.0, GOOD_AGE),
    (-0.10, GOOD_AGE),
    (0.50, None), (0.50, -1.0), (0.50, math.inf), (0.50, MAX_AGE + 0.01),
])
def test_an_unreadable_next_bid_priced_a_shadow_verdict(tmp_path, bid, age):
    """Unknown is not zero, and a quote is not a price because it arrived: a bid
    that is missing, not a number, not positive, or whose age is unknown, negative
    or past the freshness gate prices nothing; the first readable one does."""
    rig = _fired_hold30(tmp_path)
    _hold(rig, 31, bid, age)
    assert _row(rig, "HOLD30").would_exit_price is None, (bid, age)
    _hold(rig, 32, 0.88)
    row = _row(rig, "HOLD30")
    assert (row.would_exit_price, row.would_exit_at) == (0.88, _at(32).isoformat())


def test_a_quote_exactly_at_the_freshness_gate_was_refused(tmp_path):
    """The gate is inclusive, the same inequality the arms themselves use."""
    rig = _fired_hold30(tmp_path)
    _hold(rig, 31, 0.87, MAX_AGE)
    assert _row(rig, "HOLD30").would_exit_price == 0.87


def test_a_verdict_was_priced_by_a_second_look_at_the_cycle_that_fired_it(tmp_path):
    """A verdict is priced at the NEXT observation. Seeing the firing cycle again
    (the same clock reading) is not a next observation."""
    rig = _fired_hold30(tmp_path)
    _hold(rig, 30, 0.50)
    assert _row(rig, "HOLD30").would_exit_price is None
    _hold(rig, 31, 0.86)
    assert _row(rig, "HOLD30").would_exit_price == 0.86


def test_another_contracts_bid_priced_this_contracts_verdict(tmp_path):
    """Two held contracts, both HOLD30 verdicts open. The second contract's next
    observation prices only the second contract."""
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "a")
    _buy(rig.pf, 0.95, _at(0), key="b", occ=OCC2)
    for m in range(0, 30):
        _hold(rig, m, 0.92)
        _hold(rig, m, 0.92, occ=OCC2)
    _hold(rig, 30, 0.90)
    _hold(rig, 30, 0.90, occ=OCC2)
    _hold(rig, 31, 0.10, occ=OCC2)
    assert _row(rig, "HOLD30", occ=OCC2).would_exit_price == 0.10
    assert _row(rig, "HOLD30").would_exit_price is None, (
        "contract B's bid priced contract A's verdict")
    _hold(rig, 32, 0.80)
    assert _row(rig, "HOLD30").would_exit_price == 0.80


def test_a_verdict_was_priced_again_every_cycle_after_it_was_priced(tmp_path, monkeypatch):
    """Once priced, a verdict leaves the pending set: the pricing write happens once
    per verdict, not once a cycle for the rest of the lot's life."""
    calls: list[str] = []
    real = shadow_module.price_exit_shadow_verdict

    def spy(conn, **kw):
        calls.append(kw["rule"])
        return real(conn, **kw)

    monkeypatch.setattr(shadow_module, "price_exit_shadow_verdict", spy)
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 100):
        _hold(rig, m, 0.92)
    # The lot sits at 0.92 against 0.95 paid for 100 minutes: HOLD30 and HOLD60 by age, and the
    # two loser-cut arms added 13 Oct 2026 (CUT5, CUT10: under the price and never up $5).
    assert sorted(calls) == ["CUT10", "CUT5", "HOLD30", "HOLD60"], calls
    assert rig.eng._arm_pending == {}


# ==================================================================== flatten edge
def _flatten_day() -> dt.datetime:
    return dt.datetime(2026, 9, 28, 0, 0, tzinfo=D0.tzinfo)


def test_a_verdict_due_just_before_the_flatten_went_unpriced(tmp_path):
    """HOLD30 fires at 15:39; the observation at 15:40 (the flatten) is still the
    next observation and prices it, the flatten's own arms are what it skips."""
    day = _flatten_day()
    rig = Rig(tmp_path, started=day + dt.timedelta(hours=14))
    t0 = day + dt.timedelta(hours=15, minutes=9)
    rig.buy(0.95, t0, "e")
    for m in range(9, 39):
        _hold(rig, 0, 0.92, at=day + dt.timedelta(hours=15, minutes=m))
    _hold(rig, 0, 0.90, at=day + dt.timedelta(hours=15, minutes=39))
    row = _row(rig, "HOLD30", opened=t0)
    assert row is not None and row.would_exit_price is None
    _hold(rig, 0, 0.85, at=day + dt.timedelta(hours=15, minutes=40))
    assert _row(rig, "HOLD30", opened=t0).would_exit_price == 0.85


def test_the_flatten_forgot_a_verdict_it_had_not_yet_priced(tmp_path):
    """An unreadable quote at the flatten moment must not discard the verdict: the
    next readable observation still prices it."""
    day = _flatten_day()
    rig = Rig(tmp_path, started=day + dt.timedelta(hours=14))
    t0 = day + dt.timedelta(hours=15, minutes=9)
    rig.buy(0.95, t0, "e")
    for m in range(9, 39):
        _hold(rig, 0, 0.92, at=day + dt.timedelta(hours=15, minutes=m))
    _hold(rig, 0, 0.90, at=day + dt.timedelta(hours=15, minutes=39))
    _hold(rig, 0, 0.30, MAX_AGE + 50, at=day + dt.timedelta(hours=15, minutes=40))
    assert _row(rig, "HOLD30", opened=t0).would_exit_price is None
    _hold(rig, 0, 0.84, at=day + dt.timedelta(hours=15, minutes=41))
    assert _row(rig, "HOLD30", opened=t0).would_exit_price == 0.84


# ======================================================================= no ledger
def test_a_shadow_without_a_ledger_kept_work_it_could_never_do(tmp_path):
    """The lab and every test that names no ledger evaluate the arms and write
    nothing: no pending verdict waiting for a price nobody will store, no queued
    write, no marker waiting to be flushed."""
    rig = Rig(tmp_path, with_conn=False)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 33):
        _hold(rig, m, 0.92, settle=False)
        assert rig.eng._arm_outbox == [], f"minute {m}"
        assert rig.eng._arm_pending == {}, f"minute {m}"
    # HOLD30 by age; CUT5 and CUT10 (13 Oct 2026) because the lot sits under its price and never
    # got up $5. D7P5 needs a bid at +$5 first and never fires on this path.
    assert {k.arm for k, v in rig.eng._arm_done.items() if v == "fired"} == {
        "HOLD30", "CUT5", "CUT10"}
    restarted = Rig(tmp_path / "r", with_conn=False, started=_at(5))
    restarted.buy(0.95, _at(0), "old")
    _hold(restarted, 6, 0.92, settle=False)
    assert restarted.eng._arm_done, "the ineligible arms were not even decided"
    assert restarted.eng._arm_outbox == []


def test_a_queue_left_over_with_no_ledger_grew_for_ever(tmp_path):
    rig = Rig(tmp_path, with_conn=False)
    rig.eng._arm_outbox.append(("resolve", None, "x", D0))
    rig.eng._exit_arms_settle(D0, None)
    assert rig.eng._arm_outbox == []


# =================================================================== the real reason
def _two_verdicts_then_close_decision(tmp_path) -> Rig:
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 40):
        _hold(rig, m, 0.92)
    assert _row(rig, "HOLD30") is not None
    _hold(rig, 40, 0.30, close=True, reason="stop")     # the real ladder wants out
    return rig


def test_a_stale_exit_reason_named_a_lot_that_closed_much_later(tmp_path):
    """The reason stands for 150 s (two cycles) after the decision that named it,
    inclusive; one second more and the row says ``unknown``."""
    for seconds, expected in ((150, "stop"), (151, "unknown")):
        rig = _two_verdicts_then_close_decision(tmp_path / f"s{seconds}")
        at = _at(40) + dt.timedelta(seconds=seconds)
        _sell(rig, at)
        rig.eng._exit_arms_settle(at, None)
        assert _row(rig, "HOLD30").exit_reason == expected, seconds


def test_a_decision_the_ladder_took_back_named_the_reason_a_lot_closed(tmp_path):
    """The ladder wanted out at minute 40, then did not at minute 41. A sale at
    minute 41.5 is not the decision of minute 40."""
    rig = _two_verdicts_then_close_decision(tmp_path)
    _hold(rig, 41, 0.92)
    at = _at(41) + dt.timedelta(seconds=30)
    _sell(rig, at)
    rig.eng._exit_arms_settle(at, None)
    assert _row(rig, "HOLD30").exit_reason == "unknown"


def test_a_closed_lot_left_its_state_behind(tmp_path):
    """When a lot closes, everything held for it goes: its arm states, its decided
    arms, its pending verdicts, the lot itself and the contract's last reason."""
    rig = _two_verdicts_then_close_decision(tmp_path)
    for name in ("_arm_states", "_arm_done", "_arm_lots"):
        assert getattr(rig.eng, name), f"the control: {name} held nothing"
    assert rig.eng._arm_real_exit
    _hold(rig, 40.5, 0.91)
    _hold(rig, 41, 0.90, close=True)
    at = _at(41) + dt.timedelta(seconds=10)
    _sell(rig, at)
    rig.eng._exit_arms_settle(at, None)
    e = rig.eng
    assert (e._arm_states, e._arm_done, e._arm_pending, e._arm_lots, e._arm_real_exit) == (
        {}, {}, {}, {}, {})


def test_a_lot_that_closed_before_its_verdict_was_priced_was_given_a_pnl(tmp_path):
    """Unknown is not zero: a verdict whose next bid never came resolves with no
    price, no dollars and no percentage -- not 0.0."""
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 30):
        _hold(rig, m, 0.92)
    _hold(rig, 30, 0.90)                      # fires; no next observation follows
    at = _at(30) + dt.timedelta(seconds=20)
    _sell(rig, at)
    rig.eng._exit_arms_settle(at, None)
    row = _row(rig, "HOLD30")
    assert row.resolved and row.would_exit_price is None
    assert row.pnl_dollars is None and row.pnl_pct is None
    assert rig.eng._arm_pending == {}


def test_a_lots_pnl_was_taken_per_contract_not_for_the_lot(tmp_path):
    """Two contracts bought at 0.95, the verdict priced at 0.80: net is for both,
    the percentage is of what both cost."""
    rig = Rig(tmp_path)
    rig.pf.apply_fill(Fill(occ_symbol=OCC, quantity=2, price=0.95, fees=0.10,
                           filled_at=_at(0), spread_at_fill=0.04, venue="webull"),
                      fill_key="two")
    for m in range(0, 30):
        _hold(rig, m, 0.92)
    _hold(rig, 30, 0.90)
    _hold(rig, 31, 0.80)
    at = _at(31) + dt.timedelta(seconds=10)
    _sell(rig, at, qty=2)
    rig.eng._exit_arms_settle(at, None)
    row = _row(rig, "HOLD30")
    assert row.qty == 2 and row.would_exit_price == 0.80
    assert row.pnl_dollars == pytest.approx(lot_net(0.95, 0.80, 2))
    assert row.pnl_dollars == pytest.approx((0.80 - 0.95) * 100 * 2 - 0.24)
    assert row.pnl_pct == pytest.approx(row.pnl_dollars / (0.95 * 100 * 2))


# ================================================================== a full outbox
def test_a_full_outbox_dropped_the_newest_shadow_writes(tmp_path, monkeypatch):
    """Over budget, the held-back writes are bounded: past the cap the OLDEST go,
    the cap is honoured exactly, and below the cap nothing is dropped."""
    monkeypatch.setattr(_engine_module, "EXIT_ARMS_OUTBOX_MAX", 3)
    rig = Rig(tmp_path)
    over = _engine_module.time.monotonic() - 10_000.0
    rig.eng._arm_outbox[:] = [("x", i) for i in range(5)]
    rig.eng._exit_arms_settle(D0, over)
    assert rig.eng._arm_outbox == [("x", 2), ("x", 3), ("x", 4)]
    rig.eng._arm_outbox[:] = [("x", 0), ("x", 1)]
    rig.eng._exit_arms_settle(D0, over)
    assert rig.eng._arm_outbox == [("x", 0), ("x", 1)]


# ============================================================== a failing ledger
def _findings(rig: Rig, sink: list[str]) -> None:
    sink.extend(f for f in rig.eng.exit_findings() if "EXIT ARMS FAILED" in f)


def test_a_failing_shadow_write_was_reported_every_time(tmp_path, monkeypatch):
    """Two different verdict writes fail with the same exception type. Each KIND of
    failure is said once (never once per occurrence), and the two kinds are said
    separately -- a second kind of trouble must not hide behind the first."""
    def boom(*_a, **_k):
        raise RuntimeError("ledger gone")

    monkeypatch.setattr(shadow_module, "record_exit_shadow_verdict", boom)
    monkeypatch.setattr(shadow_module, "price_exit_shadow_verdict", boom)
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    said: list[str] = []
    for m in range(0, 100):
        rig.cycle(_at(m), 0.92)
        _findings(rig, said)
    assert len(said) == 2, said
    assert any("write fire" in s for s in said) and any("write price" in s for s in said)


def test_one_failed_shadow_write_stopped_the_rest_of_the_batch(tmp_path, monkeypatch):
    """HOLD30's write raises; HOLD60's, held back in the same batch behind a cycle
    that ran over budget, is still written."""
    real = shadow_module.record_exit_shadow_verdict

    def flaky(conn, **kw):
        if kw["rule"] == "HOLD30":
            raise RuntimeError("only this one")
        return real(conn, **kw)

    monkeypatch.setattr(shadow_module, "record_exit_shadow_verdict", flaky)
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    over = _engine_module.time.monotonic() - 10_000.0
    for m in range(0, 62):
        rig.cycle(_at(m), 0.92, started=over)
    assert rig.rows() == [], "control: nothing is written while over budget"
    said: list[str] = []
    rig.cycle(_at(62), 0.92)
    _findings(rig, said)
    # CUT5 and CUT10 (added 13 Oct 2026) fired on the way and are written; only HOLD30's raised.
    assert [r.rule for r in rig.verdicts()] == ["CUT5", "CUT10", "HOLD60"]
    assert len(said) == 1


def test_a_refused_write_was_never_retried(tmp_path, monkeypatch):
    """The writer reports it did not store the verdict (it returns False): the arm is
    undecided again and the next cycle's observation is written instead of lost,
    and no pricing is queued for a row that does not exist."""
    real = shadow_module.record_exit_shadow_verdict
    results: list[bool] = []

    def refuse_once(conn, **kw):
        # The subject is HOLD30's row. The loser-cut arms added 13 Oct 2026 write their own rows
        # earlier (CUT5 at minute 5), so the refusal is scoped to the arm this test is about.
        if kw["rule"] != "HOLD30":
            return real(conn, **kw)
        if not results:
            results.append(False)
            return False
        results.append(True)
        return real(conn, **kw)

    monkeypatch.setattr(shadow_module, "record_exit_shadow_verdict", refuse_once)
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 30):
        _hold(rig, m, 0.92)
    _hold(rig, 30, 0.90)                              # fires; the ledger refuses
    assert results == [False]
    assert _row(rig, "HOLD30") is None
    assert rig.eng._arm_pending == {}, "a price was queued for a row that was never written"
    _hold(rig, 31, 0.89)
    row = _row(rig, "HOLD30")
    assert row is not None and row.signal_at == _at(31).isoformat()


def test_a_refused_marker_was_never_retried(tmp_path, monkeypatch):
    real = shadow_module.record_exit_shadow_ineligible
    refused: list[str] = []

    def refuse_first(conn, **kw):
        if not refused:
            refused.append(kw["rule"])
            return False
        return real(conn, **kw)

    monkeypatch.setattr(shadow_module, "record_exit_shadow_ineligible", refuse_first)
    rig = Rig(tmp_path, started=_at(5))
    rig.buy(0.95, _at(0), "old")
    for m in range(6, 12):
        _hold(rig, m, 0.92)
    assert len(refused) == 1
    markers = {r.rule for r in rig.rows() if r.exit_reason == INELIGIBLE_RESTART_REASON}
    # every LIVE arm that needs a high this process measured (GB30C and MOM3, and since 13 Oct
    # 2026 the loser cuts and the down-tick exit; the lock LK12_6 needs one too but is studied
    # offline only since QUICK-PROFIT-2, so no marker is written)
    needs_high = {n for n, a in ARMS.items() if a.needs_high_water}
    assert needs_high == {"GB30C", "MOM3", "CUT5", "CUT10", "D7P5"}
    assert markers == needs_high, "a refused marker was lost for the whole lot"


def test_a_failing_orphan_sweep_raised_out_of_the_cycle(tmp_path, monkeypatch):
    def boom(self, *_a, **_k):
        raise RuntimeError("sweep broke")

    monkeypatch.setattr(Engine, "_exit_arms_sweep", boom)
    rig = Rig(tmp_path)
    rig.eng.reconciled = True
    rig.buy(0.95, _at(0), "lot1")
    _hold(rig, 1, 0.92)
    said: list[str] = []
    _findings(rig, said)
    assert len(said) == 1 and "sweep" in said[0]


# ========================================================== other rows on the table
def _foreign_row(rig: Rig, *, venue="webull", rule="HOLD30", opened=None, **kw):
    ok = record_exit_shadow_verdict(
        rig.conn, venue=venue, occ_symbol=OCC, opened_at=opened or _at(0), rule=rule,
        bar_ts=opened or _at(0), signal_at=_at(-100), avg_cost=0.95, qty=1, **kw)
    assert ok


def test_another_venues_row_suppressed_this_venues_verdict(tmp_path):
    rig = Rig(tmp_path)
    _foreign_row(rig, venue="simulator")
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 33):
        _hold(rig, m, 0.92)
    assert _row(rig, "HOLD30", venue="webull") is not None
    assert _row(rig, "HOLD30", venue="simulator").signal_at == _at(-100).isoformat()


def test_an_earlier_processs_verdict_was_moved_by_this_one(tmp_path):
    """The ledger already holds this lot's HOLD30 (unpriced) from a process that
    died. It stands: this process neither rewrites nor prices it."""
    rig = Rig(tmp_path)
    _foreign_row(rig)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 45):
        _hold(rig, m, 0.92 - 0.001 * m)
    row = _row(rig, "HOLD30")
    assert row.signal_at == _at(-100).isoformat()
    assert row.would_exit_price is None and row.bid_at_signal is None
    assert "HOLD30" not in {k.arm for k in rig.eng._arm_pending}


def test_a_lot_closing_resolved_rows_that_were_not_its_own(tmp_path):
    """A closing webull lot resolves its own four arms and nothing else: not another
    venue's row on the same contract and fill time, and not a different rule's row
    (the trend exit's) that happens to share the key's other columns."""
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    _foreign_row(rig, venue="simulator")
    _foreign_row(rig, rule="TR-DON(10)")
    for m in range(0, 35):
        _hold(rig, m, 0.92)
    at = _at(35)
    _sell(rig, at)
    rig.eng._exit_arms_settle(at, None)
    assert _row(rig, "HOLD30").resolved
    assert not _row(rig, "HOLD30", venue="simulator").resolved
    assert not _row(rig, "TR-DON(10)").resolved


# ===================================================================== the sweep
def test_the_orphan_sweep_ran_before_the_book_was_reconciled(tmp_path):
    """Before the first reconcile the book is not yet authoritative: nothing is
    swept. After it, once."""
    rig = Rig(tmp_path)
    _foreign_row(rig)                                 # an orphan: nothing holds this lot
    rig.eng._exit_arms_settle(D0, None)
    assert not _row(rig, "HOLD30").resolved
    rig.eng.reconciled = True
    rig.eng._exit_arms_settle(D0, None)
    assert _row(rig, "HOLD30").resolved
    assert _row(rig, "HOLD30").exit_reason == "closed_while_unwatched"


def test_the_orphan_sweep_ran_every_cycle(tmp_path):
    """Once per process: a row written after the sweep is not its business."""
    rig = Rig(tmp_path)
    rig.eng.reconciled = True
    rig.eng._exit_arms_settle(D0, None)
    _foreign_row(rig)
    rig.eng._exit_arms_settle(D0 + MIN, None)
    assert not _row(rig, "HOLD30").resolved


def test_the_orphan_sweep_resolved_a_rule_that_is_not_an_exit_arm(tmp_path):
    """The trend exit's shadow rows belong to its own resolver, never to this sweep."""
    rig = Rig(tmp_path)
    _foreign_row(rig, rule="TR-DON(10)")
    rig.eng.reconciled = True
    rig.eng._exit_arms_settle(D0, None)
    assert not _row(rig, "TR-DON(10)").resolved


# ===================================================================== SpotTrail
def _trail(points):
    from tbot.risk.exits import SpotTrail

    t = SpotTrail()
    for sec, px in points:
        t.note(px, NOW + dt.timedelta(seconds=sec))
    return t


NOW = D0 + dt.timedelta(hours=1)


def test_a_print_exactly_at_the_tolerance_was_refused():
    assert _trail([(-220, 380.0), (-100, 380.4), (0, 381.0)]).change_over(NOW) == 1.0
    assert _trail([(-220.5, 380.0), (-100, 380.4), (0, 381.0)]).change_over(NOW) is None


def test_a_reading_exactly_at_the_staleness_gate_was_refused():
    """The gate is a strict greater-than: a newest reading 120 s old still counts."""
    assert _trail([(-180, 380.0), (-120, 381.0)]).change_over(NOW) == 1.0
    assert _trail([(-180, 380.0), (-120.5, 381.0)]).change_over(NOW) is None


def test_a_reading_from_the_future_was_read_as_the_present():
    """A trail fed a reading stamped after the clock it is asked about is not a
    measurement of that moment."""
    t = _trail([(-180, 380.0), (60, 381.0)])
    assert t.earlier_reading(NOW) is not None, "control: the look-back print is there"
    assert t.change_over(NOW) is None


def test_two_prints_equally_near_the_target_chose_the_newer():
    """Tied on distance, the OLDER print is the look-back (deterministic)."""
    t = _trail([(-200, 380.0), (-160, 390.0), (0, 391.0)])
    assert t.change_over(NOW) == 11.0


def test_a_trail_without_a_source_list_became_a_flip():
    """A fixture (or a legacy caller) that sets the points directly leaves the
    source list short; that reads as 'no source stated', not as a refusal."""
    t = _trail([(-180, 380.0), (-60, 381.0), (0, 382.0)])
    t._sources = []
    assert t.change_over(NOW) == 2.0


def test_readings_with_no_source_counted_as_a_source_of_their_own():
    """Old unstamped readings followed by stamped ones are not a flip."""
    from tbot.risk.exits import SpotTrail

    t = SpotTrail()
    t.note(380.0, NOW - dt.timedelta(seconds=180))
    t.note(381.0, NOW - dt.timedelta(seconds=90))
    t.note(382.0, NOW)
    t.tag_last("webull_chain")
    assert t.change_over(NOW) == 2.0


# ================================================================== storage keys
OPENED = dt.datetime(2026, 9, 28, 14, 0, tzinfo=dt.UTC)


def _store_kw(rule="HOLD60"):
    return dict(venue="webull", occ_symbol=OCC, opened_at=OPENED, rule=rule, bar_ts=OPENED)


def _marker_kw(rule="HOLD60"):
    kw = _store_kw(rule)
    del kw["bar_ts"]                      # a marker's bar is the lot's fill time, always
    return kw


@pytest.fixture()
def db(tmp_path):
    from tbot.storage.db import connect, migrate

    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def test_a_marker_and_a_verdict_for_one_lot_made_two_rows(db):
    """Both orders: the lot has one row for the arm, whichever arrived first, and
    the first one stands."""
    stamp = OPENED + dt.timedelta(minutes=5)
    record_exit_shadow_verdict(db, signal_at=stamp, avg_cost=0.95, qty=1,
                               bid_at_signal=0.6, **_store_kw("GB30C"))
    record_exit_shadow_ineligible(db, recorded_for=stamp, avg_cost=0.95, qty=1,
                                  **_marker_kw("GB30C"))
    (row,) = load_exit_shadow(db)
    assert row.bid_at_signal == 0.6 and not row.resolved

    record_exit_shadow_ineligible(db, recorded_for=stamp, avg_cost=0.95, qty=1,
                                  **_marker_kw("MOM3"))
    record_exit_shadow_verdict(db, signal_at=stamp, avg_cost=0.95, qty=1,
                               bid_at_signal=0.6, **_store_kw("MOM3"))
    mom = [r for r in load_exit_shadow(db) if r.rule == "MOM3"]
    assert len(mom) == 1 and mom[0].exit_reason == INELIGIBLE_RESTART_REASON
    assert mom[0].bar_ts == mom[0].opened_at


def test_pricing_with_a_naive_bar_time_wrote_as_if_it_were_utc(db):
    record_exit_shadow_verdict(db, signal_at=OPENED, avg_cost=0.95, qty=1, **_store_kw())
    kw = _store_kw()
    kw["bar_ts"] = dt.datetime(2026, 9, 28, 14, 0)
    assert price_exit_shadow_verdict(db, would_exit_at=OPENED, would_exit_price=0.8, **kw) is False
    assert load_exit_shadow(db)[0].would_exit_price is None


def test_a_resolved_row_was_priced_afterwards(db):
    """A marker is resolved with no price; a late pricing call must not give it one."""
    record_exit_shadow_ineligible(db, recorded_for=OPENED, avg_cost=0.95, qty=1,
                                  **_marker_kw("GB30C"))
    assert price_exit_shadow_verdict(db, would_exit_at=OPENED, would_exit_price=0.8,
                                     **_store_kw("GB30C")) is False
    assert load_exit_shadow(db)[0].would_exit_price is None


# ================================================================= the book's lots
def test_a_legacy_position_with_partly_recorded_lots_reordered_them(tmp_path):
    """Two contracts held, one lot recorded: the unrecorded contract is the OLDER
    purchase, so it goes first and is sold first."""
    t1 = D0 + dt.timedelta(minutes=10)
    pf = Portfolio(starting_cash=10_000.0)
    pf.positions[OCC] = Position(
        occ_symbol=OCC, quantity=2, avg_cost=1.00, opened_at=D0, venue="webull",
        lots=(Lot(1, 0.80, t1, "webull"),))
    pf.apply_fill(Fill(occ_symbol=OCC, quantity=-1, price=0.9, fees=0.05,
                       filled_at=t1 + MIN, spread_at_fill=0.04, venue="webull"),
                  fill_key="s")
    assert pf.positions[OCC].lots == (Lot(1, 0.80, t1, "webull"),)


def test_a_short_lot_that_was_partly_covered_flipped_its_sign():
    """An oversell flips the book short (the only way a short exists); covering part
    of it leaves a smaller SHORT lot, same price, same clock."""
    pf = Portfolio(starting_cash=10_000.0)
    fills = [(1, 1.0, D0), (-4, 1.1, D0 + MIN), (1, 0.9, D0 + 2 * MIN)]
    for i, (qty, px, at) in enumerate(fills):
        pf.apply_fill(Fill(occ_symbol=OCC, quantity=qty, price=px, fees=0.05, filled_at=at,
                           spread_at_fill=0.04, venue="webull"), fill_key=f"f{i}")
    assert pf.positions[OCC].quantity == -2
    assert pf.positions[OCC].lots == (Lot(-2, 1.1, D0 + MIN, "webull"),)
