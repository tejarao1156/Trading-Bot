"""The exit-arms engine step (EA-2): four pre-registered arms graded per lot,
in shadow, paired with the real exit.

``Engine._exit_arms_step`` runs after ``should_exit`` on the very ``sellable`` and
``quote_age_s`` it used, queues ledger writes that are carried out after the exit
loop, and decides nothing. These tests drive ``Engine._run_exits`` cycle by cycle
against a real ledger and read the ``exit_shadow`` rows back. Every test is named
after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import random

import pytest

import tbot.engine as _engine_module
import tbot.storage.exit_shadow as shadow_module
from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.exit_arms import ARMS, ArmLot, ArmObservation, replay_arm
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.exit_shadow import INELIGIBLE_RESTART_REASON, load_exit_shadow
from tests.test_risk_rules import quote as make_quote

_REAL_SHOULD_EXIT = _engine_module.should_exit
D0 = dt.datetime(2026, 9, 28, 10, 0, tzinfo=ET)
OCC = "TSLA261002P00335000"
EXPIRY = dt.date(2026, 10, 2)
MIN = dt.timedelta(minutes=1)


def _ladder(at: dt.datetime = D0) -> CapabilityLadder:
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    utc = at.astimezone(dt.UTC)
    r.get("chain").record_success(utc, content_ts=utc)
    lad = CapabilityLadder(r)
    lad.evaluate(at, market_open=True)
    return lad


def _quote(bid: float, *, occ: str = OCC):
    return make_quote(occ_symbol=occ, expiry=EXPIRY, strike=335.0, right="P",
                      bid=bid, ask=round(bid + 0.04, 2), delta=-0.30, theta=-0.02)


def _snap(q, at: dt.datetime, spot: float | None) -> ChainSnapshot:
    return ChainSnapshot(source="webull_chain", snapshot_ts=at, ingest_ts=at,
                         spot=spot, quotes=[q], publisher_stamped=True)


def _buy(pf: Portfolio, price: float, at: dt.datetime, *, key: str, venue: str = "webull",
         occ: str = OCC) -> None:
    pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=price, fees=0.05,
                       filled_at=at, spread_at_fill=0.04, venue=venue), fill_key=key)


class Rig:
    """One engine over one portfolio and one ledger, driven a cycle at a time."""

    def __init__(self, tmp_path, *, enabled: bool = True, with_conn: bool = True,
                 started: dt.datetime = D0 - MIN, dry_run: bool = True,
                 venue: str = "webull", broker=None, pf: Portfolio | None = None,
                 conn=None, exit_rules: ExitRules | None = None):
        self.venue = venue
        self.pf = pf if pf is not None else Portfolio(starting_cash=10_000.0)
        if conn is None and with_conn:
            conn = connect(tmp_path / "ledger.sqlite3")
            migrate(conn)
        self.conn = conn
        self.broker = broker or SimulatedBroker(clock=D0)
        self.eng = Engine(
            ladder=_ladder(), portfolio=self.pf, broker=self.broker,
            config=load_config(env={}), fetch_news=lambda now: [],
            fetch_chain=lambda now: None, propose=lambda *_: [], dry_run=dry_run,
            exit_rules=exit_rules or ExitRules(), process_started_at=started,
            exit_arms_enabled=enabled, exit_shadow_conn=self.conn)

    def buy(self, price: float, at: dt.datetime, key: str) -> None:
        _buy(self.pf, price, at, key=key, venue=self.venue)

    def cycle(self, at: dt.datetime, bid: float, spot: float | None = 335.0, *,
              started: float | None = None):
        q = _quote(bid)
        if spot is not None:
            self.eng.spot_trail.note(spot, at)
        if isinstance(self.broker, SimulatedBroker):
            self.broker._clock = at
        return self.eng._run_exits(at, marks={OCC: q.mid}, snapshot=_snap(q, at, spot),
                                   started=started)

    def rows(self):
        return load_exit_shadow(self.conn) if self.conn is not None else []

    def verdicts(self, rule: str | None = None):
        return [r for r in self.rows()
                if r.exit_reason != INELIGIBLE_RESTART_REASON
                and (rule is None or r.rule == rule)]


def _at(minute: float) -> dt.datetime:
    return D0 + dt.timedelta(minutes=minute)


# ================================================================= per-lot clock
def test_a_second_lot_inherited_the_first_lots_clock(tmp_path):
    """Two buys of one contract 34 minutes apart. HOLD60 fires for lot 2 at ITS
    +60 (minute 94), not at the position's (minute 60): the replay found 4 of 11
    real second lots timed by the first lot's clock."""
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 101):
        if m == 34:
            rig.buy(0.90, _at(34), "lot2")
        rig.cycle(_at(m), 0.92)
    by = {(r.opened_at, r.rule): r for r in rig.verdicts()}
    first, second = _at(0).isoformat(), _at(34).isoformat()
    assert by[(first, "HOLD60")].signal_at == _at(60).isoformat()
    assert by[(first, "HOLD30")].signal_at == _at(30).isoformat()
    assert by[(second, "HOLD30")].signal_at == _at(64).isoformat()
    assert by[(second, "HOLD60")].signal_at == _at(94).isoformat(), (
        "lot 2's 60-minute clock started at the position's open, not at lot 2's fill")
    # And the row carries the LOT's price, not the blended 0.925.
    assert by[(second, "HOLD60")].avg_cost == 0.90
    assert by[(first, "HOLD60")].avg_cost == 0.95


def test_a_second_lot_inherited_the_first_lots_high_water_mark(tmp_path):
    """Monday 10:21's shape: lot 1 has ridden to a confirmed high of 1.00; lot 2
    is bought when the bid is already 0.81. The give-back arm for lot 2 measures
    from ITS first sellable (0.81), so a fall to 0.65 sells lot 1 (<= 0.70 x 1.00)
    but not lot 2 (its floor is 0.567)."""
    rig = Rig(tmp_path)
    rig.buy(0.90, _at(0), "lot1")
    for m in range(0, 10):
        rig.cycle(_at(m), 1.00)
    rig.buy(0.82, _at(10), "lot2")
    for m in range(10, 14):
        rig.cycle(_at(m), 0.81)
    for m in range(14, 20):
        rig.cycle(_at(m), 0.65)
    gb = {r.opened_at: r for r in rig.verdicts("GB30C")}
    assert set(gb) == {_at(0).isoformat()}, (
        "GB30C fired for lot 2 off the first lot's 1.00 high-water mark: "
        f"{sorted(gb)}")
    assert gb[_at(0).isoformat()].signal_at == _at(14).isoformat()
    assert gb[_at(0).isoformat()].bid_at_signal == 0.65


def _count_writes(monkeypatch) -> list[str]:
    """Spy on the verdict writer: every call it receives, by rule."""
    calls: list[str] = []
    real = shadow_module.record_exit_shadow_verdict

    def spy(conn, **kw):
        calls.append(kw["rule"])
        return real(conn, **kw)

    monkeypatch.setattr(shadow_module, "record_exit_shadow_verdict", spy)
    return calls


def test_a_shadow_arm_wrote_a_row_every_cycle_it_stayed_true(tmp_path, monkeypatch):
    """An arm that stays true for ninety cycles is ONE row, and the first
    observation stands (the table's key includes ``bar_ts``, so a naive writer
    makes a row a cycle). Three layers hold it -- the arm is decided once in
    memory, the ledger is asked before a write, and the key is the lot's fill
    time -- and each is asserted on its own."""
    calls = _count_writes(monkeypatch)
    asks: list[str] = []
    real_load = shadow_module.load_exit_shadow
    monkeypatch.setattr(shadow_module, "load_exit_shadow",
                        lambda conn, **kw: asks.append("ask") or real_load(conn, **kw))
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 121):
        rig.cycle(_at(m), 0.92 - 0.0005 * m)
    # Four verdicts since 13 Oct 2026: HOLD30 and HOLD60 by age, and the loser-cut arms CUT5 and
    # CUT10 (the lot sits under its price and never gets up $5). One call and one read EACH.
    assert sorted(calls) == ["CUT10", "CUT5", "HOLD30", "HOLD60"], (
        f"the writer was called {len(calls)} times for four verdicts")
    assert len(asks) == 4, (
        f"the ledger was read {len(asks)} times in 121 cycles: an arm that has "
        "fired is decided once in memory, not re-asked every cycle")
    assert all(r.bar_ts == r.opened_at for r in rig.rows()), (
        "a verdict's bar_ts is not the lot's fill time, so the table's key is not write-once")
    hold = [r for r in rig.rows() if r.rule in ("HOLD30", "HOLD60")]
    assert sorted(r.rule for r in hold) == ["HOLD30", "HOLD60"]
    assert len({(r.opened_at, r.rule) for r in rig.rows()}) == len(rig.rows())
    h30 = next(r for r in hold if r.rule == "HOLD30")
    assert h30.signal_at == _at(30).isoformat()
    assert h30.bid_at_signal == pytest.approx(0.92 - 0.0005 * 30)


def test_a_restarted_process_wrote_the_same_arm_a_second_time(tmp_path, monkeypatch):
    """The fresh engine has no memory; the ledger already holds the first row, so
    the process asks, finds it, and writes nothing."""
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 70):
        rig.cycle(_at(m), 0.92)
    before = {(r.rule, r.signal_at, r.bid_at_signal) for r in rig.verdicts()}
    assert {r[0] for r in before} == {"HOLD30", "HOLD60", "CUT5", "CUT10"}
    calls = _count_writes(monkeypatch)
    again = Rig(tmp_path, pf=rig.pf, conn=rig.conn, started=_at(65))
    for m in range(70, 80):
        again.cycle(_at(m), 0.50)
    after = {(r.rule, r.signal_at, r.bid_at_signal) for r in again.verdicts()}
    assert after == before
    assert calls == [], f"a restarted process re-wrote verdicts the ledger already held: {calls}"


def test_a_shadow_arm_was_priced_on_the_snapshot_that_fired_it(tmp_path):
    """The verdict is priced at the NEXT observation's bid; the firing
    observation's own bid is stored beside it."""
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 30):
        rig.cycle(_at(m), 0.92)
    rig.cycle(_at(30), 0.90)          # HOLD30 fires here
    row = next(r for r in rig.rows() if r.rule == "HOLD30")
    assert (row.bid_at_signal, row.would_exit_price) == (0.90, None)
    rig.cycle(_at(31), 0.86)          # the next observation prices it
    rig.cycle(_at(32), 0.40)          # later bids never re-price it
    row = next(r for r in rig.rows() if r.rule == "HOLD30")
    assert (row.bid_at_signal, row.would_exit_price) == (0.90, 0.86)
    assert row.would_exit_at == _at(31).isoformat()


def test_a_stale_next_quote_priced_a_shadow_verdict(tmp_path):
    """The next observation counts only if its bid is readable and fresh: a
    90-second-old print is skipped and the first fresh one prices the verdict."""
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 31):
        rig.cycle(_at(m), 0.92)
    stale = ChainSnapshot(source="webull_chain", snapshot_ts=_at(31) - dt.timedelta(seconds=90),
                          ingest_ts=_at(31), spot=335.0,
                          quotes=[_quote(0.70)], publisher_stamped=True)
    rig.eng._run_exits(_at(31), marks={OCC: _quote(0.70).mid}, snapshot=stale)
    assert next(r for r in rig.rows() if r.rule == "HOLD30").would_exit_price is None
    rig.cycle(_at(32), 0.88)
    assert next(r for r in rig.rows() if r.rule == "HOLD30").would_exit_price == 0.88


def test_an_arm_fired_after_the_session_flatten(tmp_path):
    """The flatten wins: a lot whose HOLD30 comes due at 15:40 (the flatten) or
    later writes no arm row, while one that comes due at 15:39 does."""
    day = dt.datetime(2026, 9, 28, 0, 0, tzinfo=ET)
    early = Rig(tmp_path / "a", started=day + dt.timedelta(hours=14))
    early.buy(0.95, day + dt.timedelta(hours=15, minutes=9), "e")
    for m in range(9, 40):
        early.cycle(day + dt.timedelta(hours=15, minutes=m), 0.92)
    # The loser-cut arms (13 Oct 2026) come due at 5 and 10 minutes, well before the flatten, and
    # write their own rows; the subject here is the arm that comes due AT the flatten.
    assert [r.rule for r in early.verdicts()] == ["CUT5", "CUT10", "HOLD30"], (
        "HOLD30 due at 15:39 belongs to the arm")
    late = Rig(tmp_path / "b", started=day + dt.timedelta(hours=14))
    late.buy(0.95, day + dt.timedelta(hours=15, minutes=10), "l")
    for m in range(10, 45):
        late.cycle(day + dt.timedelta(hours=15, minutes=m), 0.92)
    flatten = (day + dt.timedelta(hours=15, minutes=40)).isoformat()
    assert [r.rule for r in late.verdicts()] == ["CUT5", "CUT10"], (
        "an arm wrote a verdict at or after the 15:40 session-end flatten")
    assert all(r.signal_at < flatten for r in late.verdicts())


# ============================================================ restart eligibility
def test_a_restart_gave_a_giveback_arm_a_high_water_mark_it_never_measured(tmp_path):
    """A lot opened before this process started is ``ineligible_restart`` for the
    high-water arms (GB30C, MOM3) -- recorded as such, with no verdict -- while the
    time arms stay valid. The bid collapses and the underlying rises against the
    put: an eligible lot would have fired both."""
    rig = Rig(tmp_path, started=_at(5))              # the lot below predates it
    rig.buy(0.95, _at(0), "old")
    for m in range(5, 20):
        rig.cycle(_at(m), 0.95 if m < 10 else 0.30, spot=335.0 + 2 * (m - 5))
    rows = {r.rule: r for r in rig.rows()}
    assert rows["GB30C"].exit_reason == INELIGIBLE_RESTART_REASON
    assert rows["MOM3"].exit_reason == INELIGIBLE_RESTART_REASON
    assert rows["GB30C"].resolved and rows["GB30C"].would_exit_price is None
    assert rig.verdicts("GB30C") == [] and rig.verdicts("MOM3") == []
    for m in range(20, 62):
        rig.cycle(_at(m), 0.30, spot=360.0)
    assert [r.rule for r in rig.verdicts()] == ["HOLD30", "HOLD60"]


def test_a_lot_opened_after_the_restart_was_made_ineligible(tmp_path):
    """The converse: the same collapse on a lot this process watched from its
    first bid DOES fire GB30C."""
    rig = Rig(tmp_path, started=_at(-1))
    rig.buy(0.95, _at(0), "new")
    for m in range(0, 10):
        rig.cycle(_at(m), 0.95)
    for m in range(10, 14):
        rig.cycle(_at(m), 0.30)
    assert [r.rule for r in rig.verdicts("GB30C")] == ["GB30C"]
    assert not [r for r in rig.rows() if r.exit_reason == INELIGIBLE_RESTART_REASON]


# =========================================================== close and resolve
def test_a_lot_that_closed_stayed_unresolved(tmp_path):
    """FIFO: selling one of two lots resolves the OLDER lot's rows (with the real
    exit's reason) and leaves the newer lot's rows open."""
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 20):
        if m == 10:
            rig.buy(0.90, _at(10), "lot2")
        rig.cycle(_at(m), 0.92)
    for m in range(20, 45):
        rig.cycle(_at(m), 0.92)
    assert {r.opened_at for r in rig.verdicts()} == {_at(0).isoformat(), _at(10).isoformat()}
    assert not any(r.resolved for r in rig.verdicts())
    # A sell consumes the first lot.
    rig.pf.apply_fill(Fill(occ_symbol=OCC, quantity=-1, price=0.88, fees=0.07,
                           filled_at=_at(45), spread_at_fill=0.04, venue="webull"),
                      fill_key="sell1")
    rig.cycle(_at(45), 0.88)
    first = [r for r in rig.verdicts() if r.opened_at == _at(0).isoformat()]
    second = [r for r in rig.verdicts() if r.opened_at == _at(10).isoformat()]
    assert first and all(r.resolved and r.resolved_at == _at(45).isoformat() for r in first)
    assert second and not any(r.resolved for r in second)
    h30 = next(r for r in first if r.rule == "HOLD30")
    # the arm's own P&L at S1 (priced at the next observation), net of $0.12 fees
    assert h30.exit_reason == "unknown"            # no real decision named it
    assert h30.would_exit_price is not None
    assert h30.pnl_dollars == pytest.approx((h30.would_exit_price - 0.95) * 100 - 0.12)


def test_a_closed_lot_was_resolved_with_the_reason_the_real_exit_fired(tmp_path):
    """The real exit's reason travels onto the shadow rows it closes."""
    broker = SimulatedBroker(clock=D0)
    rig = Rig(tmp_path, dry_run=False, venue="simulator", broker=broker)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 32):
        rig.cycle(_at(m), 0.92)
    out = rig.cycle(_at(32), 0.30)            # the stop fires and the sell goes out
    assert out and "closed" in out[0], out
    assert not rig.pf.open_positions
    rows = rig.verdicts()
    assert rows and all(r.resolved and r.exit_reason == "stop" for r in rows), [
        (r.rule, r.exit_reason) for r in rows]


def test_a_lot_that_closed_while_the_bot_was_down_stayed_open_for_ever(tmp_path):
    """A row left unresolved by an earlier process whose lot is no longer in the
    book is closed once, after the first reconcile, with the reason stated."""
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 35):
        rig.cycle(_at(m), 0.92)
    assert rig.verdicts("HOLD30") and not rig.verdicts("HOLD30")[0].resolved
    # The process dies; the lot is sold meanwhile; a new process starts flat.
    flat = Portfolio(starting_cash=10_000.0)
    fresh = Rig(tmp_path, pf=flat, conn=rig.conn, started=_at(200))
    fresh.eng.reconciled = True
    fresh.cycle(_at(200), 0.90)
    row = fresh.verdicts("HOLD30")[0]
    assert row.resolved and row.exit_reason == "closed_while_unwatched"
    # Held lots are never swept.
    kept = Rig(tmp_path / "k")
    kept.buy(0.95, _at(0), "lot1")
    for m in range(0, 35):
        kept.cycle(_at(m), 0.92)
    again = Rig(tmp_path, pf=kept.pf, conn=kept.conn, started=_at(40))
    again.eng.reconciled = True
    again.cycle(_at(40), 0.92)
    assert not again.verdicts("HOLD30")[0].resolved


# ================================================================ never a hazard
def test_a_shadow_arm_error_skipped_the_real_exit(tmp_path, monkeypatch):
    """An exception inside the arm step must not stop ``should_exit`` or the sell:
    the stop fires, the order goes, the position closes, and the failure is said."""
    broker = SimulatedBroker(clock=D0)
    rig = Rig(tmp_path, dry_run=False, venue="simulator", broker=broker)
    rig.buy(0.95, _at(0), "lot1")

    def boom(*_a, **_k):
        raise RuntimeError("the shadow broke")

    monkeypatch.setattr(Engine, "_exit_arms_step", boom)
    out = rig.cycle(_at(5), 0.30)
    assert out and "closed" in out[0], out
    assert not rig.pf.open_positions, "the shadow's error stopped the real sell"
    assert any("EXIT ARMS FAILED" in f for f in rig.eng.exit_findings())


def test_a_shadow_settle_error_skipped_the_real_exit(tmp_path, monkeypatch):
    broker = SimulatedBroker(clock=D0)
    rig = Rig(tmp_path, dry_run=False, venue="simulator", broker=broker)
    rig.buy(0.95, _at(0), "lot1")

    def boom(*_a, **_k):
        raise RuntimeError("the flush broke")

    monkeypatch.setattr(Engine, "_exit_arms_settle", boom)
    out = rig.cycle(_at(5), 0.30)
    assert out and "closed" in out[0], out
    assert not rig.pf.open_positions


def test_a_shadow_write_error_raised_out_of_the_cycle(tmp_path):
    """A ledger that cannot be written (closed connection) is recorded; the cycle
    does not raise and the sell still goes."""
    broker = SimulatedBroker(clock=D0)
    rig = Rig(tmp_path, dry_run=False, venue="simulator", broker=broker)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 31):
        rig.cycle(_at(m), 0.92)
    rig.conn.close()
    out = rig.cycle(_at(32), 0.30)
    assert out and "closed" in out[0], out
    assert not rig.pf.open_positions


def test_the_shadow_never_placed_an_order(tmp_path):
    """Four arms fire, a lot closes by the real ladder's own sell, and the
    broker saw exactly that one sell: the shadow submitted, cancelled, amended
    and previewed nothing."""
    calls: list[str] = []

    class Spy(SimulatedBroker):
        def submit(self, intent, idempotency_key):
            calls.append("submit")
            return super().submit(intent, idempotency_key)

        def cancel(self, order_id):
            calls.append("cancel")
            return super().cancel(order_id)

    broker = Spy(clock=D0)
    rig = Rig(tmp_path, dry_run=False, venue="simulator", broker=broker)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 65):
        rig.cycle(_at(m), 0.92)
    assert calls == [], f"the shadow reached the broker: {calls}"
    # HOLD30 and HOLD60 by age, and CUT5 and CUT10 (added 13 Oct 2026: under the price, never up $5)
    assert sorted(r.rule for r in rig.verdicts()) == ["CUT10", "CUT5", "HOLD30", "HOLD60"]


def test_the_arm_code_touched_the_broker_by_a_method_the_spy_did_not_know(tmp_path, monkeypatch):
    """Behavioural, and the real proof that the shadow cannot trade: a broker that
    records EVERY method called on it (not only submit and cancel, which a spy
    subclass names by hand and so can never see a verb nobody thought of) is
    watched across a whole life of a lot -- restart marker, fires, pricing, sale,
    resolution, orphan sweep -- and the arm code, step and settle, must not have
    called a single one. Both entry points are asserted to have run, so a green
    test cannot mean the code was never reached."""
    class Recording:
        def __init__(self, inner):
            self._inner = inner
            self.calls: list[str] = []

        def __getattr__(self, name):
            attr = getattr(self._inner, name)
            if not callable(attr):
                return attr

            def call(*args, **kwargs):
                self.calls.append(name)
                return attr(*args, **kwargs)
            return call

    broker = Recording(SimulatedBroker(clock=D0))
    rig = Rig(tmp_path, venue="simulator", broker=broker)
    rig.eng.reconciled = True                      # let the orphan sweep run too
    ran: list[str] = []
    seen_by_arm_code: list[str] = []
    for name in ("_exit_arms_step", "_exit_arms_settle"):
        real = getattr(Engine, name)

        def wrapped(self, *a, _real=real, _name=name, **k):
            before = len(broker.calls)
            try:
                return _real(self, *a, **k)
            finally:
                ran.append(_name)
                seen_by_arm_code.extend(broker.calls[before:])
        monkeypatch.setattr(Engine, name, wrapped)

    rig.buy(0.95, _at(-5), "before_the_restart")
    rig.buy(0.95, _at(0), "after")
    for m in range(0, 65):
        rig.cycle(_at(m), 0.92 if m < 40 else 0.80)
    rig.pf.apply_fill(Fill(occ_symbol=OCC, quantity=-2, price=0.80, fees=0.10,
                           filled_at=_at(65), spread_at_fill=0.04, venue="simulator"),
                      fill_key="out")
    rig.cycle(_at(65), 0.80)

    assert "_exit_arms_step" in ran and "_exit_arms_settle" in ran, ran
    assert rig.verdicts() and all(r.resolved for r in rig.verdicts()), "control: it did its work"
    assert seen_by_arm_code == [], f"the arm code called the broker: {seen_by_arm_code}"


def test_the_arm_step_has_no_path_to_a_broker():
    """A coarse structural tripwire, kept because it is free: nothing the shadow
    calls names a trading verb or the broker at all, and the pure module imports no
    broker. A verb nobody listed passes it; the behavioural test above
    (``..._by_a_method_the_spy_did_not_know``) is the proof."""
    import ast
    import inspect
    import textwrap

    import tbot.risk.exit_arms as arms_mod
    banned = {"submit", "cancel", "amend", "preview", "place_order", "protect",
              "TradeClient", "broker"}
    for name in ("_exit_arms_step", "_exit_arms_settle", "_exit_arms_apply",
                 "_exit_arms_sweep", "_exit_arms_resolve_row", "_arm_lots_of"):
        tree = ast.parse(textwrap.dedent(inspect.getsource(getattr(Engine, name))))
        used = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        used |= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        assert not (used & banned), (name, used & banned)
        assert not any(isinstance(n, (ast.Import, ast.ImportFrom)) for n in ast.walk(tree)), name
    imported = {n.module or "" for n in ast.walk(ast.parse(inspect.getsource(arms_mod)))
                if isinstance(n, ast.ImportFrom)}
    imported |= {a.name for n in ast.walk(ast.parse(inspect.getsource(arms_mod)))
                 if isinstance(n, ast.Import) for a in n.names}
    assert not [m for m in imported if "broker" in m or "webull" in m], imported


def test_the_shadow_waited_on_the_ledger_before_the_real_sell(tmp_path):
    """Ledger writes are carried out after the exit loop. With a cycle already
    over its budget nothing is written, and the held-back writes land on the next
    cycle: a slow ledger can never be what delays a sell."""
    import time

    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 30):
        rig.cycle(_at(m), 0.92)
    rig.cycle(_at(30), 0.92, started=time.monotonic() - 1_000.0)
    # CUT5 and CUT10 (13 Oct 2026) fired on minutes 5 and 10 and were written on time; HOLD30,
    # due on the over-budget cycle, is the one held back.
    assert [r for r in rig.rows() if r.rule == "HOLD30"] == [], (
        "a write was made on a cycle that was over its deadline")
    rig.cycle(_at(31), 0.92)
    hold30 = [r for r in rig.verdicts() if r.rule == "HOLD30"]
    assert [r.rule for r in hold30] == ["HOLD30"]
    assert hold30[0].signal_at == _at(30).isoformat()


def test_an_unreadable_bid_became_a_fired_giveback(tmp_path):
    """Unknown is not zero: cycles with no bid or a stale one fire nothing and
    write nothing (GB30C), while the clock arm is unaffected."""
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 10):
        rig.cycle(_at(m), 0.95)
    # a collapse nobody could read: the book is 120 s old
    for m in range(10, 20):
        old = _at(m) - dt.timedelta(seconds=120)
        snap = ChainSnapshot(source="webull_chain", snapshot_ts=old, ingest_ts=_at(m),
                             spot=335.0, quotes=[_quote(0.20)], publisher_stamped=True)
        rig.eng._run_exits(_at(m), marks={OCC: _quote(0.20).mid}, snapshot=snap)
    assert rig.verdicts("GB30C") == []


def test_a_lot_with_an_unnamed_venue_was_graded_as_the_simulator(tmp_path):
    """A lot whose fill and position name no venue is not graded: unknown is not
    the simulator."""
    rig = Rig(tmp_path, venue="unknown")
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 40):
        rig.cycle(_at(m), 0.92)
    assert rig.rows() == []


def test_the_rows_name_their_venue(tmp_path):
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 35):
        rig.cycle(_at(m), 0.92)
    assert {r.venue for r in rig.rows()} == {"webull"}


def test_a_source_flip_inside_the_momentum_window_fired_the_arm(tmp_path):
    """MOM3's spot leg differences the underlying across ~3 minutes. A window that
    straddles a source flip is two clocks, not one move, and is not measured: the
    arm waits for a window from one book (minute 18) instead of firing on the
    flip (minute 17)."""
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 24):
        spot = 335.0 + max(0, m - 14) * 1.0
        rig.eng.spot_trail.note(spot, _at(m))
        rig.eng.spot_trail.tag_last("cboe_delayed" if m < 15 else "webull_chain")
        q = _quote(0.95)
        rig.eng._run_exits(_at(m), marks={OCC: q.mid}, snapshot=_snap(q, _at(m), spot))
    fired = rig.verdicts("MOM3")
    assert [r.signal_at for r in fired] == [_at(18).isoformat()]


# ============================================================== requirement zero
class _Recorder(SimulatedBroker):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.sent: list[tuple] = []

    def submit(self, intent, idempotency_key):
        self.sent.append((idempotency_key, intent.quantity, intent.limit_price,
                          [(leg.side.value, leg.quote.occ_symbol) for leg in intent.legs]))
        return super().submit(intent, idempotency_key)


def _scenario(seed: int, tmp_path, monkeypatch, **engine_kw):
    """A seeded random day: lots bought and sold, a drifting bid and underlying,
    real sells through the simulator. Returns everything the real path produced."""
    import tbot.engine as engmod

    rng = random.Random(seed)
    decisions: list[str] = []

    def spy(**kw):
        d = _REAL_SHOULD_EXIT(**kw)
        decisions.append(repr((sorted((k, repr(v)) for k, v in kw.items()), d)))
        return d

    monkeypatch.setattr(engmod, "should_exit", spy)
    broker = _Recorder(clock=D0)
    rig = Rig(tmp_path, dry_run=False, venue="simulator", broker=broker,
              started=D0 - MIN, **engine_kw)
    bid, spot, out, looks = 0.95, 335.0, [], []
    held_key = 0
    for m in range(0, 240):
        at = _at(m)
        bid = max(0.05, round(bid + rng.uniform(-0.04, 0.04), 2))
        spot = round(spot + rng.uniform(-0.6, 0.6), 2)
        room = len(rig.pf.positions) == 0 or rig.pf.positions[OCC].quantity < 3
        if room and rng.random() < 0.08:
            held_key += 1
            _buy(rig.pf, round(bid + 0.04, 2), at, key=f"b{held_key}", venue="simulator")
        out.append(tuple(rig.cycle(at, bid, spot)))
        looks.append(dict(rig.eng.last_exit_look))
    book = {k: (v.quantity, v.avg_cost, v.opened_at, v.lots) for k, v in rig.pf.positions.items()}
    return rig, {"closed": out, "looks": looks, "orders": broker.sent,
                 "decisions": decisions, "book": book, "cash": rig.pf.cash}


def test_the_exit_arms_switched_off_changed_nothing(tmp_path, monkeypatch):
    """Requirement zero. With ``exit_arms_enabled`` False the order stream, every
    ``should_exit`` call and its decision, every exit look and the book are
    identical to an engine that has no such switch at all -- on seeded random
    days. The same is true with the switch ON: the shadow decides nothing."""
    for seed in (1, 2, 3, 4, 5):
        base = tmp_path / f"base{seed}"
        base.mkdir()
        _, plain = _scenario(seed, base, monkeypatch, enabled=False, with_conn=False)
        off_dir = tmp_path / f"off{seed}"
        off_dir.mkdir()
        off_rig, off = _scenario(seed, off_dir, monkeypatch, enabled=False)
        on_dir = tmp_path / f"on{seed}"
        on_dir.mkdir()
        on_rig, on = _scenario(seed, on_dir, monkeypatch, enabled=True)
        assert plain["orders"], f"seed {seed} never sold: the scenario proves nothing"
        assert off == plain, f"seed {seed}: the switch OFF changed the real path"
        assert on == plain, f"seed {seed}: the shadow changed the real path"
        # Off touches nothing at all ...
        assert off_rig.rows() == []
        assert not (off_rig.eng._arm_states or off_rig.eng._arm_lots or off_rig.eng._arm_done
                    or off_rig.eng._arm_pending or off_rig.eng._arm_outbox
                    or off_rig.eng._arm_real_exit)
        # ... and on, the same days did write evidence.
        assert on_rig.rows(), f"seed {seed}: the switch ON wrote nothing"


def test_the_arm_step_ran_with_the_switch_off(tmp_path, monkeypatch):
    """The step is skipped before it touches anything: it is never even called."""
    called: list[str] = []
    monkeypatch.setattr(Engine, "_exit_arms_step",
                        lambda *a, **k: called.append("step"))
    monkeypatch.setattr(Engine, "_exit_arms_settle",
                        lambda *a, **k: called.append("settle"))
    rig = Rig(tmp_path, enabled=False)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 5):
        rig.cycle(_at(m), 0.92)
    assert called == []
    rig.eng.exit_arms_enabled = True
    rig.cycle(_at(5), 0.92)
    assert called == ["step", "settle"]
    rig.eng.exit_arms_enabled = False
    rig.cycle(_at(6), 0.92)
    assert called == ["step", "settle"]


# ================================================================ live == replay
def _paths():
    def steady(m):                      # clocks only
        return 0.92, 335.0

    def collapse(m):                    # up to 1.00, then a fall to 0.62 at minute 20
        return (1.00 if m < 20 else 0.62), 335.0

    def flash(m):                       # one-cycle spike must not raise the high
        return {12: 1.40}.get(m, 0.95 if m < 25 else 0.64), 335.0

    def rising_spot(m):                 # the underlying rises against the put
        return 0.95, 335.0 + (0.0 if m < 15 else 1.0 * (m - 14))

    return {"steady": steady, "collapse": collapse, "flash": flash,
            "rising_spot": rising_spot}


@pytest.mark.parametrize("name", ["steady", "collapse", "flash", "rising_spot"])
def test_the_live_arm_and_the_replay_arm_agree_on_identical_inputs(tmp_path, name):
    """One implementation: the live engine step and ``replay_arm`` fed the same
    observations decide each arm at the same observation, with the same firing bid
    -- including a path that never fires GB30C or MOM3 (``None == None`` proves
    nothing, so the four paths between them make every arm fire; eight arms since 2026-10-05)."""
    path = _paths()[name]
    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    obs: list[ArmObservation] = []
    history: list[tuple[dt.datetime, float]] = []
    n = 70
    for m in range(n):
        bid, spot = path(m)
        q = _quote(bid)
        age = _snap(q, _at(m), spot).quote_age_for(q)
        obs.append(ArmObservation(
            venue="webull", occ=OCC, at=_at(m), sellable=bid, quote_age_s=age,
            underlying=spot, spot_history=tuple(h for h in history if h[0] < _at(m))))
        history.append((_at(m), spot))
        rig.cycle(_at(m), bid, spot)
    lot = ArmLot("webull", OCC, "P", _at(0), 0.95, 1)
    rules = ExitRules()
    fired_live = {}
    for arm in ARMS.values():
        out = replay_arm(arm, lot, obs, flatten_at=None,
                         process_started_at=D0 - MIN, rules=rules)
        live = [r for r in rig.verdicts(arm.name)]
        if out.status == "fired":
            assert len(live) == 1, (name, arm.name, out)
            assert live[0].signal_at == out.at.isoformat(), (name, arm.name)
            assert live[0].bid_at_signal == out.verdict.bid_at_signal, (name, arm.name)
            fired_live[arm.name] = out.index
        else:
            assert live == [], (name, arm.name, [r.signal_at for r in live])
    # CUT5 / CUT10 / D7P5 were added on 2026-10-13 (STACK-1 / DYN-LITE; eleven live arms in all
    # with the three offline). steady sits under the price all along: both cuts. collapse is
    # paid + $5.00 for twenty minutes (so the cuts' reach protects it) and then falls: the
    # down-tick exit fires at the fall. flash's spike to 1.40 protects it from the cuts and arms
    # the down-tick exit, which fires at the very next reading; rising_spot never leaves 0.95.
    expected = {"steady": {"HOLD30", "HOLD60", "CUT5", "CUT10"},
                "collapse": {"HOLD30", "HOLD60", "GB30C", "MOM3", "D7P5"},
                # The one-cycle spike is a bid the lot could have been sold into, so the
                # raw-bid take-profit added on 2026-10-05 (TP8) fires on it by design; the
                # confirmed-high GB30C is what the spike must NOT raise. (TP15, TP25 and the
                # lock are studied offline only since QUICK-PROFIT-2 and are not run here.)
                "flash": {"HOLD30", "HOLD60", "GB30C", "MOM3", "TP8", "D7P5"},
                "rising_spot": {"HOLD30", "HOLD60", "MOM3"}}[name]
    assert set(fired_live) == expected, (name, fired_live)
