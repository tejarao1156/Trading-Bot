"""The brakes, the book and the way out of a position.

Seven defects found by audit, every one of them in the path between "the book
says we are down" and "the desk stops buying". They share a file because they
share a shape: each is a control that looked like it was working -- the test
passed, the log line appeared, the panel rendered -- while the thing it
controlled went on happening.

Every test here is named after the mistake and fails against the code as it
stood.
"""
import datetime as dt

import pytest

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.drawdown import DrawdownHalt, float_state
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio, affordable_cap
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_risk_rules import quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
CFG = {**load_config(env={}), **LEGACY_FRIDAY, "capital": 500.0, "max_position_fraction": 0.50,
       "drawdown_halt_fraction": 0.50,
       "kill_switch_daily_loss_fraction": 0.50}
"""The live configuration, at the account this module was measured against.

Every figure below -- $130 of float equity, a $250 position ceiling, $366 of
reserve -- was computed by hand against a $500 book whose position limit is
half of it. The operator moved the live float to $1,000 on 2026-09-15 and
`max_position_fraction` to 0.25 with it, which leaves the *ceiling* at $250 but
would have rebased every one of those figures.

So the account is stated here rather than inherited. The module keeps testing
the mechanism at the size it documents, and everything else -- the halt
fractions, the delta band, the exit ladder -- still comes from the live config,
where a change SHOULD reach these tests.
"""


# --------------------------------------------------------------- scaffolding
def ladder_at(now: dt.datetime) -> CapabilityLadder:
    """A ladder with every source healthy, confirmed up to L4."""
    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.register("news", expected_gap_s=1080)
    for name in reg.sources:
        reg.get(name).record_success(now.astimezone(dt.UTC),
                                     content_ts=now.astimezone(dt.UTC))
    lad = CapabilityLadder(reg)
    lad.evaluate(now, market_open=True)
    lad.evaluate(now, market_open=True)
    return lad


def engine_for(pf: Portfolio, snap: ChainSnapshot, *, now: dt.datetime = OPEN,
               propose=None, **kw) -> Engine:
    defaults = dict(
        ladder=ladder_at(now),
        portfolio=pf,
        broker=SimulatedBroker(clock=now),
        config=CFG,
        fetch_news=lambda _now: [],
        fetch_chain=lambda _now: snap,
        propose=propose or (lambda *_: []),
        exit_rules=ExitRules(),
        dry_run=False,
    )
    defaults.update(kw)
    return Engine(**defaults)


def snapshot_of(*quotes, at: dt.datetime = OPEN) -> ChainSnapshot:
    return ChainSnapshot(source="cboe", snapshot_ts=at, ingest_ts=at,
                         spot=372.80, quotes=list(quotes))


def bought(pf: Portfolio, occ: str, price: float, at: dt.datetime,
           qty: int = 1, key: str | None = None) -> None:
    pf.apply_fill(Fill(occ_symbol=occ, quantity=qty, price=price, fees=0.0,
                       filled_at=at, spread_at_fill=0.04),
                  fill_key=key or f"buy-{occ}-{at.isoformat()}")


def sold(pf: Portfolio, occ: str, price: float, at: dt.datetime,
         qty: int = 1, key: str | None = None) -> None:
    pf.apply_fill(Fill(occ_symbol=occ, quantity=-qty, price=price, fees=0.0,
                       filled_at=at, spread_at_fill=0.04),
                  fill_key=key or f"sell-{occ}-{at.isoformat()}")


def entries(result) -> list:
    return [o for o in result.orders if not (o.intent.meta or {}).get("exit")]


# =========================================================== 1. the dead bid
def test_a_bid_that_goes_to_zero_does_not_freeze_the_desk_for_ever():
    """Four correct behaviours composing into a trap with no way out.

    A zero bid makes ``OptionQuote.mid`` None, so the contract gets no mark,
    so ``Portfolio.unpriceable`` names it, so the ladder returns L1_FROZEN and
    ``may_open`` is False -- for the rest of the process's life, because
    nothing can restore a mark to a contract nobody bids on. The exit fires
    every cycle and achieves nothing: the venue rejects a sell with no
    two-sided quote, and the engine wrote **"did not fill; cancelled"**, a
    phrase that reads like an ordinary resting order.

    Measured on the live universe: the affordable book is entirely far out of
    the money -- max |delta| 0.2512 at the $250 cap -- so a bid collapsing to
    0.00 after an adverse move is ordinary, not exotic.

    Three things have to be true after it: the desk is still open for the rest
    of the world, the position is reported as STRANDED with the venue's own
    reason, and the book stops carrying it at what was paid for it.
    """
    occ = "TSLA260916C00385000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 9, 16), strike=385.0,
              bid=0.0, ask=0.05, last=0.03)
    assert q.mid is None, "a zero bid has no mid; that is the premise"
    snap = snapshot_of(q)

    pf = Portfolio(starting_cash=500.0)
    bought(pf, occ, 1.22, OPEN - dt.timedelta(hours=1))
    eng = engine_for(pf, snap, marks=dict)

    for n in range(8):
        result = eng.tick(OPEN + dt.timedelta(minutes=n))

    assert result.level.may_open, (
        "one contract nobody bids on has shut the whole desk, permanently: "
        f"{result.errors}")
    stranded = [e for e in result.errors if "STRANDED" in e]
    assert stranded, f"nothing named the position as stranded: {result.errors}"
    assert "no two-sided quote" in stranded[0], (
        f"the venue's own reason never reached the record: {stranded[0]}")
    assert result.exits and "did not fill; cancelled" not in result.exits[0], (
        f"an unsellable position still reads as a resting order: {result.exits}")

    # And the book no longer prices it at what was paid for it. `equity()` with
    # no marks at all is the *realised* reading and is deliberately untouched;
    # what changes is the marked one, which is what the dashboard and every
    # sizing gate read.
    marks, lines = eng._mark_the_unsellable({}, snap, market_open=True)
    assert marks[occ] == 0.0, (
        "a contract with no bid is still carried at the ask it was bought at")
    assert lines and "STRANDED" in lines[0]
    assert pf.equity() == pytest.approx(500.0), (
        "the realised reading must stay at cost, or one bad print latches the "
        "cumulative halt")


def test_a_missing_mark_with_a_two_sided_quote_still_freezes_the_desk():
    """The other half of the same distinction, and the dangerous direction.

    "This contract has no bid" is permanent and must not shut the desk. "The
    feed did not price something with a live two-sided market" is a data
    failure and must, exactly as before. Loosening the freeze for the second
    case would be trading blind.
    """
    occ = "TSLA260918C00380000"
    q = quote(occ_symbol=occ, bid=1.18, ask=1.22)
    snap = snapshot_of(q)
    pf = Portfolio(starting_cash=500.0)
    bought(pf, occ, 1.20, OPEN - dt.timedelta(hours=1))
    eng = engine_for(pf, snap, marks=dict)

    # One cycle, because this position *can* be sold: the quote is two-sided,
    # UNPRICEABLE fires and the exit fills, which is the whole difference from
    # the stranded case above.
    result = eng.tick(OPEN)

    assert not result.level.may_open, (
        "a position the bot cannot price, on a live two-sided market, is a "
        "data failure and the desk must stay frozen on it")
    assert any("unpriceable" in e for e in result.errors), result.errors


# =============================================== 2. the flatten window is narrow
def test_a_position_cannot_be_opened_one_cycle_before_the_flatten():
    """The window is measured in minutes and the loop advances in cycles.

    ``too_late_to_open``'s own docstring calls the claim arithmetic: "inside
    this window the position cannot survive to the next cycle". The arithmetic
    was right inside the window and wrong immediately outside it, because
    nothing subtracted one cycle length. At 15:39:30 there are 20.5 minutes to
    the bell, the entry is allowed, and the very next tick sixty seconds later
    returns SESSION_END: a round trip -- $10 of measured friction on the one
    real fill inside the $250 cap, 8.2% of a $122 position -- to hold a
    contract for sixty seconds.
    """
    from tbot.risk.exits import ExitReason, should_exit, too_late_to_open

    entry = dt.datetime(2026, 9, 8, 15, 39, 30, tzinfo=ET)
    one_cycle_later = entry + dt.timedelta(seconds=CFG["cycle_seconds"])

    # The half of the arithmetic that was always true: the next tick flattens it.
    flattened = should_exit(now=one_cycle_later, entry_price=1.22, mark=1.22,
                            opened_at=entry, expiry=dt.date(2026, 9, 18),
                            rules=ExitRules())
    assert flattened.reason is ExitReason.SESSION_END, flattened

    assert too_late_to_open(entry, ExitRules()), (
        "a position was opened one cycle before the flatten that closes it")

    # A full cycle earlier there is still room for a hold, and the gate must
    # not creep any wider than the one cycle it is short.
    assert not too_late_to_open(entry - dt.timedelta(seconds=90), ExitRules())


# ===================================== 3. a clear lowers the halt for ever
def test_a_cleared_halt_rearms_after_the_float_recovers_and_falls_again():
    """One operator clear became a permanent 74% halt on a 50% rule.

    ``clear`` records ``resume_below`` as the realised float equity the halt
    **armed** at, and the halt always arms *past* its level -- it is evaluated
    after the loss is realised, so the overshoot is the size of the position
    that crossed it. ``arm`` then refuses for ever while equity is above that
    figure, and nothing refreshes it. Executed against the real module: a halt
    armed at $130 on a $250 level left the desk trading all the way down to
    $129.99 on every future episode, including one starting from a whole $500
    float -- $120 of the float, 24%, unprotected for the life of the account.
    """
    path_dir = None  # set below; kept out of the signature for readability
    del path_dir

    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "drawdown_halt.json"
        halt = DrawdownHalt(path)
        pf = Portfolio(starting_cash=500.0)

        day1 = dt.datetime(2026, 9, 1, 15, 0, tzinfo=ET)
        day2 = dt.datetime(2026, 9, 2, 15, 0, tzinfo=ET)
        day3 = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)

        # A $370 loss on a $500 float: realised float equity $130 against a
        # $250 halt level, which is the 74% overshoot the auditor measured.
        bought(pf, "A", 3.70, day1)
        sold(pf, "A", 0.00, day1 + dt.timedelta(minutes=1))
        assert float_state(pf, CFG, {}).realised_float_equity == pytest.approx(130.0)
        assert halt.arm(float_state(pf, CFG, {}), day1)
        assert halt.clear(by="test", now=day1)
        assert halt.record().resume_below == pytest.approx(130.0)

        # The desk recovers all the way back to a whole float.
        bought(pf, "B", 1.00, day2)
        sold(pf, "B", 4.70, day2 + dt.timedelta(minutes=1))
        recovered = float_state(pf, CFG, {})
        assert recovered.realised_float_equity == pytest.approx(500.0)
        assert pf.reserve == 0.0, "nothing is swept at exactly the float"

        eng = engine_for(pf, snapshot_of(), now=day3, drawdown_halt=halt)
        eng.tick(day3)
        assert halt.record().resume_below is None, (
            "the acknowledgement of a drawdown that is over is still standing")

        # And now it falls again, to exactly the halt level.
        bought(pf, "C", 2.50, day3)
        sold(pf, "C", 0.00, day3 + dt.timedelta(minutes=1))
        fallen = float_state(pf, CFG, {})
        assert fallen.realised_float_equity == pytest.approx(250.0)
        assert fallen.breached

        result = eng.tick(day3 + dt.timedelta(minutes=2))
        assert halt.record().halted, (
            "a 50% halt has silently become a 74% one for the life of the "
            "account")
        assert result.drawdown_halt, result.errors


def test_an_acknowledged_breach_is_reported_on_every_cycle_it_stands():
    """Two panels contradicting each other, permanently, with no explanation.

    While a cleared acknowledgement holds, ``_drawdown_gate`` returned None --
    so ``result.drawdown_halt`` was empty, nothing reached the rejection table
    and the dashboard's halt field stayed blank -- while ``/api/drawdown``
    served the same cycle's ``float_state`` with ``breached: true``. The desk
    is trading a breached book on an operator's say-so, which is a fact the
    record has to carry rather than an absence.
    """
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        halt = DrawdownHalt(Path(tmp) / "drawdown_halt.json")
        pf = Portfolio(starting_cash=500.0)
        at = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
        bought(pf, "A", 3.70, at - dt.timedelta(days=2))
        sold(pf, "A", 0.00, at - dt.timedelta(days=2) + dt.timedelta(minutes=1))

        assert halt.arm(float_state(pf, CFG, {}), at)
        assert halt.clear(by="test", now=at)

        eng = engine_for(pf, snapshot_of(), now=at, drawdown_halt=halt)
        result = eng.tick(at)

        assert result.drawdown_halt is None, (
            "an acknowledged breach must not shut the desk; the clear would "
            "be a no-op")
        assert any("acknowledg" in e.lower() for e in result.errors), (
            "the cycle record says nothing about a book that is still "
            f"breached: {result.errors}")


# ====================================== 4. the brakes read a pre-exit book
def _one_exit_from_the_halt() -> tuple[Portfolio, ChainSnapshot, str]:
    """A book one stop-loss away from the cumulative halt level.

    The auditor's measured case: a $500 float, $134 of realised loss over
    09-09..09-11 (no single day at 10%, so no streak), and one position opened
    today at $2.28. Marks say $0.70.
    """
    occ = "TSLA260918C00380000"
    held = quote(occ_symbol=occ, bid=0.68, ask=0.72, last=0.70)
    offered = quote(occ_symbol="TSLA260918C00390000", strike=390.0,
                    bid=0.99, ask=1.01, last=1.00)
    pf = Portfolio(starting_cash=500.0)
    old = OPEN - dt.timedelta(days=3)
    bought(pf, "OLD", 2.00, old)
    sold(pf, "OLD", 0.66, old + dt.timedelta(minutes=5))    # -$134
    bought(pf, occ, 2.28, OPEN - dt.timedelta(minutes=30))
    assert float_state(pf, CFG, {}).realised_float_equity == pytest.approx(366.0)
    return pf, snapshot_of(held, offered), occ


def _propose_the_offer(snap: ChainSnapshot):
    offered = snap.quotes[1]

    def propose(_snap, _clusters, _result):
        return [OrderIntent(
            legs=[Leg(quote=offered, side=Side.BUY)], quantity=1,
            limit_price=1.02, submitted_at=OPEN,
            profit_target=offered.round_trip_friction() * 10,
            quote_age_s=60.0, underlying_age_s=5.0)]

    return propose


def test_a_stop_that_breaches_the_halt_stops_the_same_cycle():
    """All four loss brakes were read from a book that had not exited yet.

    ``tick`` computed the kill switch, the drawdown halt and the streak halt at
    step 2, from the book as it stood **before** the exit stage -- and the exit
    stage is the only thing in the cycle that can realise a loss. The approval
    gate 140 lines later re-read those same strings. So on the one cycle where
    a stop takes the desk across the line, every brake still read "clear" and
    the entry loop ran: measured, a fresh $104 contract bought with $208 left
    of a $500 float, 50% of everything remaining, committed sixty seconds
    before the latch armed.
    """
    import tempfile
    from pathlib import Path

    # The kill switch is disabled here so that the drawdown halt is the only
    # brake under test; it has its own regression below.
    cfg = {**CFG, "kill_switch_daily_loss_fraction": 0.0}

    with tempfile.TemporaryDirectory() as tmp:
        halt = DrawdownHalt(Path(tmp) / "drawdown_halt.json")
        pf, snap, occ = _one_exit_from_the_halt()
        eng = engine_for(pf, snap, config=cfg, drawdown_halt=halt,
                         marks=lambda: {occ: 0.70,
                                        "TSLA260918C00390000": 1.00},
                         propose=_propose_the_offer(snap))
        result = eng.tick(OPEN)

        assert result.exits and "stop" in result.exits[0], result.exits
        assert float_state(pf, cfg, {}).breached, (
            "the exit did not take the book past the halt level")
        assert halt.record().halted, "the latch never armed on the cycle that broke it"
        assert result.drawdown_halt, (
            "the cycle reports no halt on the cycle that armed one")
        assert not entries(result), (
            "a position was opened on the cycle the halt armed: "
            f"{[o.intent.legs[0].quote.occ_symbol for o in entries(result)]}")


def test_the_same_cycles_entry_would_otherwise_have_been_bought():
    """The control for the two tests above, and the reason they are not vacuous.

    Without a brake wired the identical cycle buys the identical contract, so
    a refusal in those tests is the brake and not some unrelated rule.
    """
    cfg = {**CFG, "kill_switch_daily_loss_fraction": 0.0}
    pf, snap, occ = _one_exit_from_the_halt()
    eng = engine_for(pf, snap, config=cfg, drawdown_halt=None,
                     marks=lambda: {occ: 0.70, "TSLA260918C00390000": 1.00},
                     propose=_propose_the_offer(snap))
    result = eng.tick(OPEN)
    assert entries(result), (
        f"the control never reached a fill: {[str(d) for d in result.decisions]}")


def test_a_stop_that_trips_the_kill_switch_stops_the_same_cycle():
    """The same defect through the other brake.

    ``killed`` was computed at step 2 and handed to the ladder there, so the
    level carrying ``may_open`` was struck with ``kill_switch=False`` on the
    one cycle that engaged it.
    """
    cfg = {**CFG, "kill_switch_daily_loss_fraction": 0.50,
           "drawdown_halt_fraction": 0.0}
    pf, snap, occ = _one_exit_from_the_halt()
    eng = engine_for(pf, snap, config=cfg,
                     marks=lambda: {occ: 0.70, "TSLA260918C00390000": 1.00},
                     propose=_propose_the_offer(snap))
    result = eng.tick(OPEN)

    assert result.exits and "stop" in result.exits[0], result.exits
    day = OPEN.date()
    assert pf.day_loss_fraction(day, equity=pf.float_equity({})) >= 0.50
    assert not entries(result), (
        "the kill switch engaged on this cycle and the cycle still bought")
    assert any("kill switch" in e for e in result.errors), result.errors


# ================================ 5. the remedy that double-charges the ledger
def test_the_drawdown_remedy_does_not_tell_the_operator_to_lower_capital_alone(
        tmp_path, capsys):
    """The printed advice sent the operator to the one action that hurts.

    ``rebuild_portfolio`` replays every fill ever recorded onto the new
    ``starting_cash``, so lowering capital charges the historical losses a
    second time. Executed: a $500 float that has lost $250 replays at
    ``TBOT_CAPITAL=250`` to cash **-$130.40** on an account that really holds
    $119.60, and every equity-sized gate then reads a negative number. This is
    the one moment in the system's life when an operator is most likely to
    follow the instruction -- at maximum drawdown, under a standing halt.
    """
    from tbot.risk.drawdown import main

    halt = DrawdownHalt(tmp_path / "drawdown_halt.json")
    pf = Portfolio(starting_cash=500.0)
    bought(pf, "A", 2.50, OPEN)
    sold(pf, "A", 0.00, OPEN + dt.timedelta(minutes=1))
    assert halt.arm(float_state(pf, CFG, {}), OPEN)

    assert main(["--clear", "--by", "test"], halt=halt) == 0
    printed = capsys.readouterr().out

    assert "ledger" in printed.lower(), (
        "the remedy still names TBOT_CAPITAL without naming the ledger the "
        f"replay would recharge:\n{printed}")
    assert "If you mean to go on trading at the size that is actually left, " \
           "lower it" not in printed


def test_a_book_with_no_float_equity_ranks_nothing_rather_than_the_declared_cap():
    """"Rank only what you can buy", inverted at the worst moment.

    ``affordable_cap`` falls back to the declared capital whenever live float
    equity is not positive, so a book with nothing left ranked contracts at the
    full $250 cap that R2 would then reject at $0 -- and on the negative-cash
    replay above it ranks at $125 against a cap R2 computes as negative.
    """
    pf = Portfolio(starting_cash=500.0)
    bought(pf, "A", 5.00, OPEN)
    sold(pf, "A", 0.00, OPEN + dt.timedelta(minutes=1))
    assert pf.float_equity() == pytest.approx(0.0)

    assert affordable_cap(CFG, pf) == 0.0, (
        "a book with no float equity is still ranking contracts at the "
        "declared cap")
    # A book that has never traded still ranks at the mandate, and a book with
    # money left still ranks off what it has.
    assert affordable_cap(CFG, None) == pytest.approx(250.0)
    assert affordable_cap(CFG, Portfolio(starting_cash=500.0)) == pytest.approx(250.0)


# ==================================== 6. R10 has never evaluated anything
def test_no_rule_context_producer_leaves_a_rule_unable_to_evaluate(monkeypatch):
    """R10 returned PASS for every order this system has ever evaluated.

    ``RuleContext`` declares ``front_iv`` and ``baseline_iv`` with None
    defaults and ``r10_event_guard`` short-circuits on the first line when
    either is missing. There are two construction sites in ``src`` and neither
    passed them, so the rule had passing tests and no effect -- the shape this
    repository already has a name for.

    The data is one call away: the 2026-09-03 fixture this suite runs on prices
    the next day's expiry at 72.6% implied against 44-46% for every later one,
    the exact 28-point kink R10's docstring measures.
    """
    import tbot.engine as engine_mod
    from tbot.risk.rules import RuleContext

    seen = []
    real = engine_mod.evaluate

    def spy(intent, ctx, **kw):
        seen.append(ctx)
        return real(intent, ctx, **kw)

    monkeypatch.setattr(engine_mod, "evaluate", spy)

    near = quote(occ_symbol="TSLA260904C00380000", expiry=dt.date(2026, 9, 4),
                 bid=1.98, ask=2.02, last=2.00, iv=0.7258, delta=0.30)
    snap = snapshot_of(near)
    pf = Portfolio(starting_cash=500.0)

    def propose(_s, _c, _r):
        return [OrderIntent(legs=[Leg(quote=near, side=Side.BUY)], quantity=1,
                            limit_price=2.02, submitted_at=OPEN,
                            profit_target=near.round_trip_friction() * 10,
                            quote_age_s=60.0, underlying_age_s=5.0)]

    eng = engine_for(pf, snap, propose=propose, dry_run=True, marks=dict)
    eng.fetch_chain = lambda _now: _fixture_snapshot()
    eng.tick(OPEN)

    assert seen, "no order was ever evaluated"
    ctx = seen[0]
    optional = [f for f in RuleContext.__dataclass_fields__.values()
                if f.default is None]
    assert optional, "this guard has nothing left to check"
    for field in optional:
        assert getattr(ctx, field.name) is not None, (
            f"the engine builds a RuleContext with {field.name} unset, so "
            f"every rule that reads it cannot evaluate and passes by default")


def _fixture_snapshot() -> ChainSnapshot:
    """The captured Cboe book, which carries a real term structure."""
    import gzip
    from pathlib import Path

    from tbot.data.chain import parse_cboe

    with gzip.open(Path(__file__).parent / "fixtures"
                   / "tsla_chain_20260903.json.gz", "rb") as fh:
        raw = fh.read()
    return parse_cboe(raw, ingest_ts=dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC),
                      asof=dt.date(2026, 9, 3))


def test_the_event_guard_refuses_the_kink_it_was_written_for():
    """And it refuses the measured case once it can see the surface.

    A 1-DTE call while the front expiry prices 72.6% against a 44.6% baseline:
    28 points of event premium on a contract the desk will hold for at most two
    trading hours and then sell at the bid, where the crush arrives at the next
    open -- after SESSION_END has already flattened it.
    """
    from tbot.risk.rules import evaluate

    snap = _fixture_snapshot()
    near = quote(occ_symbol="TSLA260904C00380000", expiry=dt.date(2026, 9, 4),
                 bid=1.98, ask=2.02, last=2.00, iv=0.7258, delta=0.30)
    pf = Portfolio(starting_cash=500.0)
    eng = engine_for(pf, snap, dry_run=True, marks=dict)

    front, baseline, _curve = eng._term_structure(snap, dt.date(2026, 9, 3))
    assert front == pytest.approx(0.7258, abs=0.001)
    assert baseline == pytest.approx(0.4457, abs=0.001)

    intent = OrderIntent(legs=[Leg(quote=near, side=Side.BUY)], quantity=1,
                         limit_price=2.02, submitted_at=OPEN,
                         profit_target=near.round_trip_friction() * 10,
                         quote_age_s=60.0, underlying_age_s=5.0)
    ctx = eng._rule_context(dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET),
                            {}, snap)
    decision = evaluate(intent, ctx)
    assert "R10" in decision.reason_codes, str(decision)


# ================================= 7. a stop withdraws nothing from the book
def test_a_stopped_out_thesis_is_not_re_armed_on_the_next_cycle():
    """Sixty seconds after a stop, the same book buys the same thesis back.

    The entry decision is a pure function of the current snapshot: no rule and
    no proposer input reads what was just closed, ``max_concurrent_positions``
    is 1 so the slot is free the moment the exit fills, and the chain refreshes
    every 120s so the ranking has not moved. Measured sequence on a $500 float:
    10:05 buy $150, 10:40 stop -$75, 10:41 re-buy, 11:20 stop -$75, 11:21
    re-buy, 12:05 stop -- the session ends -$225, 45% of the float, from one
    thesis the market falsified three times in two hours, and the kill switch
    engages only on the cycle *after* the third loss.
    """
    occ = "TSLA260918C00380000"
    held = quote(occ_symbol=occ, bid=0.59, ask=0.61, last=0.60)
    other = quote(occ_symbol="TSLA260918C00390000", strike=390.0,
                  bid=0.59, ask=0.61, last=0.60)
    snap = snapshot_of(held, other)

    pf = Portfolio(starting_cash=500.0)
    bought(pf, occ, 1.20, OPEN - dt.timedelta(minutes=35))

    def propose_same(_s, _c, _r):
        return [OrderIntent(legs=[Leg(quote=held, side=Side.BUY)], quantity=1,
                            limit_price=0.61, submitted_at=OPEN,
                            profit_target=held.round_trip_friction() * 10,
                            quote_age_s=60.0, underlying_age_s=5.0)]

    eng = engine_for(pf, snap, marks=lambda: {occ: 0.60,
                                              "TSLA260918C00390000": 0.60},
                     propose=propose_same)
    first = eng.tick(OPEN)
    assert first.exits and "stop" in first.exits[0], first.exits
    # Sharper than the auditor's sequence, and measured here: exits run before
    # entries inside one tick, so the re-buy does not even wait sixty seconds.
    assert not entries(first), (
        "the contract was stopped out and bought back on the same cycle")

    again = eng.tick(OPEN + dt.timedelta(seconds=60))
    assert not entries(again), (
        "the thesis the market just falsified was bought straight back")
    assert any("stopped out" in e for e in again.errors), again.errors
    assert not pf.open_positions, "the stop did not close the position"


def test_a_different_contract_is_still_allowed_after_a_stop():
    """The control: a cooldown on the contract that stopped, not on the desk."""
    occ = "TSLA260918C00380000"
    held = quote(occ_symbol=occ, bid=0.59, ask=0.61, last=0.60)
    other = quote(occ_symbol="TSLA260918C00390000", strike=390.0,
                  bid=0.59, ask=0.61, last=0.60)
    snap = snapshot_of(held, other)

    pf = Portfolio(starting_cash=500.0)
    bought(pf, occ, 1.20, OPEN - dt.timedelta(minutes=35))

    def propose_other(_s, _c, _r):
        return [OrderIntent(legs=[Leg(quote=other, side=Side.BUY)], quantity=1,
                            limit_price=0.61, submitted_at=OPEN,
                            profit_target=other.round_trip_friction() * 10,
                            quote_age_s=60.0, underlying_age_s=5.0)]

    eng = engine_for(pf, snap, marks=lambda: {occ: 0.60,
                                              "TSLA260918C00390000": 0.60},
                     propose=propose_other)
    result = eng.tick(OPEN)
    assert result.exits and "stop" in result.exits[0], result.exits
    assert entries(result), (
        f"the cooldown blocked an unrelated contract: {again_why(result)}")


def again_why(result) -> str:
    return f"{result.errors} {[str(d) for d in result.decisions]}"


def test_yesterdays_loss_does_not_block_this_mornings_entry():
    """The bound on the cooling-off period, and it is deliberate.

    Nothing here is carried overnight, so every position is flattened at the
    bell for SESSION_END -- at a small loss more often than not, because the
    clock decided it rather than the thesis. Measured against the exchange
    calendar, a contract closed at 15:45 is 0.25 trading hours old at the next
    open, so an unbounded two-hour window would refuse it for the first 1.75
    hours of the following session for a loss nothing was falsified by.
    """
    occ = "TSLA260918C00380000"
    pf = Portfolio(starting_cash=500.0)
    yesterday = dt.datetime(2026, 9, 2, 15, 45, tzinfo=ET)
    bought(pf, occ, 1.20, yesterday - dt.timedelta(minutes=30))
    sold(pf, occ, 1.00, yesterday)

    eng = engine_for(pf, snapshot_of(), marks=dict)
    this_morning = dt.datetime(2026, 9, 3, 9, 45, tzinfo=ET)
    assert occ in pf.closed_at_a_loss_since(yesterday - dt.timedelta(days=1))
    assert occ not in eng._cooling_off(this_morning), (
        "a position the bell closed yesterday is still being held back today")
    # And the same loss inside the session it happened in does hold it back.
    assert occ in eng._cooling_off(yesterday + dt.timedelta(minutes=1))


def test_a_cooldown_survives_the_restart_that_forgets_it():
    """Nine forced restarts in one recorded session, so in-process memory alone
    is not memory. The book is replayed from the ledger, so the fact that this
    contract's last round trip closed at a loss survives with it."""
    occ = "TSLA260918C00380000"
    pf = Portfolio(starting_cash=500.0)
    bought(pf, occ, 1.20, OPEN - dt.timedelta(minutes=35))
    sold(pf, occ, 0.59, OPEN - dt.timedelta(minutes=1))

    closed = pf.closed_at_a_loss_since(OPEN - dt.timedelta(hours=2))
    assert occ in closed, "the book cannot say what it just lost money on"
    assert pf.closed_at_a_loss_since(OPEN + dt.timedelta(minutes=1)) == []


def test_a_colliding_resubmit_does_not_charge_the_days_budget_twice():
    """``_record_entry`` charged the day for a position the book never opened.

    ``_idempotency_key`` is deterministic in the limit to two decimals, and
    ``_attempt_settled`` only advances the attempt counter when an order was
    terminal *without* fills. So a re-entry on an identical limit gets the
    already-filled order handed back, ``Portfolio.apply_order`` dedupes it away
    -- and the day's spend and trade count were charged a second time for a
    fill that happened once.
    """
    occ = "TSLA260918C00380000"
    q = quote(occ_symbol=occ, bid=1.39, ask=1.41)
    snap = snapshot_of(q)
    pf = Portfolio(starting_cash=500.0)
    eng = engine_for(pf, snap, marks=dict, exit_rules=None)

    order = eng.broker.submit(
        OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                    limit_price=1.42, submitted_at=OPEN),
        "entry|2026-09-03|TSLA260918C00380000:buy:1|1|1.42#0")
    assert order.fills

    eng._record_entry(order, OPEN)
    pf.apply_order(order)
    spent, trades = eng.spent_today(OPEN), eng.trades_today(OPEN)

    # The same order handed back a second time, which is what `submit` does
    # when the key collides.
    eng._record_entry(order, OPEN)
    pf.apply_order(order)
    assert eng.spent_today(OPEN) == spent, (
        "the day's budget was charged twice for one fill")
    assert eng.trades_today(OPEN) == trades
