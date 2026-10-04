"""2026-09-22, 09:32:41: the simulator closed three positions held at Webull.

The sequence, from the evidence:

* **2026-09-21 18:16 ET.** A launchd plist edit removed
  ``TBOT_PROTECTIVE_ORDERS_ENABLED``. The ``bootout``/``bootstrap`` that applied
  it re-read the plist, and ``TBOT_ALLOW_WEBULL`` -- which had never been *in*
  the plist, only in the environment the running process had inherited -- went
  with it.
* **19:17.** The new process came up on the in-process ``SimulatedBroker``
  while the book held positions opened at Webull. Nothing raised. The
  capability ladder read L4. ``reconcile`` ran every cycle and found nothing,
  because the simulator has nothing to find. The dashboard was green for
  fourteen hours.
* **09:32:41 the next morning.** The theta exit fired on three positions and
  ``SimulatedBroker.submit`` filled all three::

      09:32:41  TSLA260925C00402500  qty -1 @ $0.62  venue=simulator
      09:32:41  TSLA260925C00400000  qty -2 @ $0.80  venue=simulator
      09:32:41  TSLA260925C00397500  qty -3 @ $1.01  venue=simulator

  The book went flat. The venue never received a sell. Six contracts expiring
  2026-09-25 were left at Webull with nothing watching them, and every cap
  afterwards sized against a book that was $586 light.

Two things had to be true at once for that to happen, and both are asserted
here in their own right:

* **The engine never compared the venues.** A grep of ``engine.py`` for
  ``pos.venue|position.venue|.venue !=|.venue ==|mismatch`` returned no
  matches. The sale was submitted without anything asking where the position
  was.
* **The book absorbed the result.** ``Portfolio.apply_fill`` compared venues on
  the branch that *adds* to a position and nowhere else, and all it did there
  was relabel the position ``"webull+simulator"``. The branch that *closes* a
  position -- the one that ran that morning -- did not look at all, so three
  simulator fills were recorded as closes of Webull positions.

Every test below is named after the mistake. The legitimate cases -- simulator
selling a simulator position, Webull selling a Webull one -- are asserted in
the same file, because a refusal that also refuses the normal path is not a
fix.
"""
import datetime as dt
import logging

import pytest

from tbot.broker.base import VENUE_UNKNOWN, Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote, parse_occ_symbol
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import (
    Portfolio,
    VenueMismatch,
    venue_parts,
    venues_disagree,
)

# The morning itself. 09:32:41 Eastern on Tuesday 2026-09-22, two minutes and
# forty-one seconds after the opening bell.
THE_MORNING = dt.datetime(2026, 9, 22, 9, 32, 41, tzinfo=ET)
# When the three were bought, at Webull, the previous session.
OPENED = dt.datetime(2026, 9, 19, 10, 5, tzinfo=ET)

# The three contracts, their sizes, what they cost and what the simulator
# filled them at. The symbols, the sizes and the sale prices are the ledger's
# own; the entry prices are chosen so that the rule which fires is the one that
# fired that morning -- THETA, decay outrunning the remaining upside -- rather
# than the stop, which would reach the same submit by a different door and
# would prove less.
ORPHANS = (
    ("TSLA260925C00402500", 1, 1.00, 0.62),
    ("TSLA260925C00400000", 2, 1.25, 0.80),
    ("TSLA260925C00397500", 3, 1.55, 1.01),
)


# -------------------------------------------------------------- the fixtures
def _quote(occ: str, *, bid: float, ask: float) -> OptionQuote:
    root, expiry, right, strike = parse_occ_symbol(occ)
    return OptionQuote(
        occ_symbol=occ, root=root, expiry=expiry, right=right, strike=strike,
        bid=bid, ask=ask, bid_size=40, ask_size=40, last=(bid + ask) / 2,
        volume=900, open_interest=2500, iv=0.55, delta=0.18, gamma=0.02,
        # Decay outrunning the remaining upside, which is what fired that
        # morning. The sign is the venue's: theta is quoted per day, negative.
        theta=-0.9, vega=0.2)


def _snapshot(quotes, at: dt.datetime = THE_MORNING) -> ChainSnapshot:
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=at, ingest_ts=at,
                         spot=395.0, quotes=list(quotes))


def _ladder(at: dt.datetime = THE_MORNING) -> CapabilityLadder:
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    utc = at.astimezone(dt.UTC)
    r.get("chain").record_success(utc, content_ts=utc)
    lad = CapabilityLadder(r)
    lad.evaluate(at, market_open=True)
    return lad


def _book_at(venue: str, *, cash: float = 1042.23) -> Portfolio:
    """The book as it stood at 09:32:40, three positions opened at ``venue``."""
    pf = Portfolio(starting_cash=cash)
    for occ, qty, paid, _sold in ORPHANS:
        pf.apply_fill(
            Fill(occ_symbol=occ, quantity=qty, price=paid, fees=0.05,
                 filled_at=OPENED, spread_at_fill=0.08, venue=venue),
            fill_key=f"entry:{occ}")
    return pf


def _engine(portfolio: Portfolio, broker, snapshot: ChainSnapshot | None,
            **kw) -> Engine:
    base = dict(
        ladder=_ladder(), portfolio=portfolio, broker=broker,
        config=load_config(env={}),
        fetch_news=lambda now: [], fetch_chain=lambda now: snapshot,
        propose=lambda *_: [], dry_run=False, exit_rules=ExitRules(),
        # Every held contract priced, so an unpriceable position is not what
        # pins the ladder at L0 and returns `tick` before the stage under test.
        marks=_marks,
    )
    base.update(kw)
    return Engine(**base)


def _marks() -> dict[str, float]:
    return {occ: sold for occ, _q, _p, sold in ORPHANS}


def _quotes():
    # A bid at the price the simulator actually filled each of them at.
    return [_quote(occ, bid=sold, ask=sold + 0.06)
            for occ, _q, _p, sold in ORPHANS]


class _WebullShaped(SimulatedBroker):
    """The simulator, wearing the name of the venue that holds the book.

    It exists for the *legitimate* case: Webull selling a Webull position must
    still work, and the only thing a test needs from a venue adapter to prove
    that is its name on the orders and fills it produces.
    """

    venue = "webull"


# ============================================ 1. the sale, refused at source
def test_the_simulator_never_sells_a_position_held_at_another_venue():
    """The whole of 09:32:41, reconstructed, and refused.

    Three positions held at Webull, an in-process ``SimulatedBroker``, and a
    theta exit that fires on all three. The simulator has no holding check of
    any kind -- correctly, it is a market model and not a custodian -- so the
    only thing that can stop this is the engine, before ``submit``.
    """
    pf = _book_at("webull")
    broker = SimulatedBroker(clock=THE_MORNING)
    eng = _engine(pf, broker, _snapshot(_quotes()))

    lines = eng._run_exits(THE_MORNING, marks=_marks(),
                           snapshot=_snapshot(_quotes()))

    # Nothing was offered to the broker at all.
    assert broker.reconcile() == [], (
        "the simulator was asked to sell contracts resting at Webull")
    # The book still holds every one of them, at Webull, unchanged.
    assert len(pf.open_positions) == 3
    for occ, qty, _paid, _sold in ORPHANS:
        assert pf.positions[occ].quantity == qty
        assert pf.positions[occ].venue == "webull"
    # And it said so, per position, naming both venues.
    assert len(lines) == 3
    for occ, _q, _p, _s in ORPHANS:
        line = next(a_line for a_line in lines if occ in a_line)
        # The rule that fired that morning, so this is the sequence and not
        # merely a sequence: decay outrunning the remaining upside.
        assert "theta:" in line
        assert "REFUSED" in line
        assert "webull" in line and "simulator" in line
        # The exit panel's own answer for "why is this still open".
        reason, detail = eng.last_exit_look[occ]
        assert reason == "VENUE MISMATCH"
        assert "webull" in detail and "simulator" in detail


def test_a_refused_cross_venue_exit_is_silent_outside_the_log():
    """A refusal that only logs is the failure it is trying to stop.

    56,669 warnings of one kind were logged in this repository without anyone
    noticing. The finding has to reach ``CycleResult.errors``, because that is
    what ``app._record_refusals`` writes to the rejection table and what
    ``/api/blockers`` renders, and it has to reach the cycle summary line,
    because that is what an operator reads at a glance.
    """
    pf = _book_at("webull")
    eng = _engine(pf, SimulatedBroker(clock=THE_MORNING),
                  _snapshot(_quotes()))

    result = eng.tick(THE_MORNING)

    assert len(result.venue_mismatches) == 3, (
        "the cycle did not name the positions its broker is not holding")
    # Durable: every line is in `errors`, which is the rejection table.
    for line in result.venue_mismatches:
        assert line in result.errors
        assert "webull" in line and "simulator" in line
    # Loud: in capitals in the one line the log gets per cycle.
    assert "VENUE MISMATCH 3" in result.summary()


def test_the_orphan_is_only_noticed_when_something_tries_to_sell_it():
    """Fourteen hours passed between the broker swap and the sale.

    A check that runs only at the moment of the sale reports the disaster. The
    condition was true from 19:17 the previous evening, on every one of those
    cycles, and on none of them did the exit rules want out of anything. The
    interlock runs after ``reconcile`` and before any decision, so a cycle that
    proposes nothing and exits nothing still says the book and the broker have
    parted company.
    """
    pf = _book_at("webull")
    # Rules that want out of nothing: a fresh position, a mark above entry.
    eng = _engine(pf, SimulatedBroker(clock=OPENED),
                  _snapshot(_quotes(), at=OPENED))
    quiet = OPENED + dt.timedelta(minutes=1)

    result = eng.tick(quiet)

    assert result.exits == [], "this cycle was supposed to want out of nothing"
    assert len(result.venue_mismatches) == 3
    assert all(m in result.errors for m in result.venue_mismatches)


def test_the_book_and_the_broker_parted_company_while_the_market_was_shut():
    """The swap happened at 19:17, and 19:17 is not a trading cycle.

    Of the fourteen hours between the broker changing under the book and the
    sale going out, all but the last three minutes were a shut market or a
    pre-bell cycle -- and ``tick`` returns early on both, above every stage
    that reconciles or trades. A check placed after that return would have
    said nothing until 09:32:41, which is the moment the damage was done. So
    the interlock runs before it, and it needs no venue call to do so: it
    compares the book's own labels against ``broker.venue``, which is an
    attribute of the object in this process.
    """
    # 19:17 ET on 2026-09-21, three hours and seventeen minutes after the bell.
    the_swap = dt.datetime(2026, 9, 21, 19, 17, tzinfo=ET)
    pf = _book_at("webull")
    eng = _engine(pf, SimulatedBroker(clock=the_swap), None)

    result = eng.tick(the_swap)

    assert result.market_open is False, "this cycle was meant to be shut"
    assert len(result.venue_mismatches) == 3
    assert all(m in result.errors for m in result.venue_mismatches)
    assert "VENUE MISMATCH 3" not in result.summary(), (
        "a shut market prints one line and it is 'market closed'")


# ==================================== 2. the book, which absorbed the result
def test_a_fill_whose_venue_is_not_the_positions_venue_is_refused_not_relabelled():
    """The second line, and on 2026-09-22 there was no first.

    A simulator sell against a Webull position. ``apply_fill`` used to take the
    closing branch without looking at the venue at all: the gain was realised,
    the position emptied, and the close recorded under ``venue="webull"``
    because that is what the opening fill had written. The contract stayed at
    Webull. Nothing raised.
    """
    pf = _book_at("webull")
    occ, qty, _paid, sold = ORPHANS[0]
    before = pf.positions[occ]

    with pytest.raises(VenueMismatch) as caught:
        pf.apply_fill(
            Fill(occ_symbol=occ, quantity=-qty, price=sold, fees=0.05,
                 filled_at=THE_MORNING, spread_at_fill=0.06,
                 venue="simulator"),
            fill_key="the-phantom-close")

    exc = caught.value
    assert exc.occ_symbol == occ
    assert exc.held_at == "webull" and exc.fill_venue == "simulator"
    assert exc.held == qty and exc.quantity == -qty
    # Both venues in the sentence, not just a type name.
    assert "webull" in str(exc) and "simulator" in str(exc)

    # Nothing moved. Not the position, not the cash, not the realised total.
    after = pf.positions[occ]
    assert after == before
    assert pf.realised_pnl == 0.0
    assert after.venue == "webull", "the position was relabelled rather than kept"
    # And the key is not retained, so a retry after the broker is repaired
    # books rather than being swallowed as a duplicate.
    assert not pf.has_fill("the-phantom-close")


def test_the_label_named_both_venues_instead_of_refusing_the_second():
    """Adding to a Webull position from the simulator produced a hyphen.

    ``"webull+simulator"`` described the contradiction instead of stopping it,
    and struck a weighted-average cost across two books that is true of
    neither.
    """
    pf = _book_at("webull")
    occ = ORPHANS[0][0]

    with pytest.raises(VenueMismatch):
        pf.apply_fill(
            Fill(occ_symbol=occ, quantity=1, price=0.70, fees=0.05,
                 filled_at=THE_MORNING, venue="simulator"),
            fill_key="the-second-venue")

    pos = pf.positions[occ]
    assert pos.venue == "webull"
    assert "+" not in (pos.venue or "")
    assert pos.quantity == ORPHANS[0][1], "the add was absorbed"
    assert pos.avg_cost == pytest.approx(ORPHANS[0][2])


def test_an_order_whose_fills_name_another_venue_is_half_booked():
    """All of an order's fills, or none of them.

    ``apply_order`` applied fills in a loop. Raising from inside it would leave
    the ledger and the book disagreeing about an order that is one row in
    ``order_events`` -- the rule this repository already holds on the discovery
    path -- so the check is a separate pass before anything is applied.
    """
    pf = _book_at("webull")
    occ_a, qty_a, _pa, sold_a = ORPHANS[0]
    occ_b, qty_b, _pb, sold_b = ORPHANS[1]
    q = _quote(occ_a, bid=sold_a, ask=sold_a + 0.06)
    order = PlacedOrder(
        order_id="sim-1", idempotency_key="two-legs",
        status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=q, side=Side.SELL)],
                           quantity=qty_a, limit_price=sold_a,
                           submitted_at=THE_MORNING),
        submitted_at=THE_MORNING,
        fills=[
            # The first leg names the venue that holds it; the second does not.
            Fill(occ_symbol=occ_a, quantity=-qty_a, price=sold_a, fees=0.05,
                 filled_at=THE_MORNING, venue="webull"),
            Fill(occ_symbol=occ_b, quantity=-qty_b, price=sold_b, fees=0.05,
                 filled_at=THE_MORNING, venue="simulator"),
        ],
        venue="webull")

    with pytest.raises(VenueMismatch):
        pf.apply_order(order)

    assert pf.positions[occ_a].quantity == qty_a, (
        "the first leg was booked before the second was refused")
    assert pf.positions[occ_b].quantity == qty_b
    assert pf.realised_pnl == 0.0


# ============================================== 3. unknown is not a mismatch
def test_a_position_from_a_pre_venue_ledger_became_unsellable():
    """Unknown provenance is not a disagreement, and refusing it strands a book.

    ``VENUE_UNKNOWN`` is what a fill replayed off a ledger written before the
    venue column existed reads as, and what a ``Broker`` that has not named
    itself declares. Reading either as "not my venue" would make every such
    position permanently unsellable -- the same failure this interlock exists
    to prevent, arriving by the other door.
    """
    assert venues_disagree("webull", "simulator") is True
    assert venues_disagree("webull", VENUE_UNKNOWN) is False
    assert venues_disagree(VENUE_UNKNOWN, "webull") is False
    assert venues_disagree(None, "webull") is False
    assert venues_disagree("webull", None) is False
    assert venues_disagree("webull", "webull") is False
    # A legacy hyphenated label overlaps both sides: already a recorded
    # contradiction, and re-refusing it would strand the position.
    assert venues_disagree("webull+simulator", "webull") is False
    assert venues_disagree("webull+simulator", "simulator") is False

    pf = Portfolio(starting_cash=1000.0)
    occ = ORPHANS[0][0]
    pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=1.55, fees=0.05,
                       filled_at=OPENED, venue=VENUE_UNKNOWN),
                  fill_key="pre-venue-ledger")
    # It sells, and the fill that closes it is booked.
    assert pf.apply_fill(
        Fill(occ_symbol=occ, quantity=-1, price=1.90, fees=0.05,
             filled_at=THE_MORNING, venue="simulator"),
        fill_key="the-close") is True
    assert pf.positions[occ].quantity == 0


def test_the_two_spellings_of_a_venue_label_agree():
    """``web/api._venue_parts`` is the display-side twin of ``venue_parts``.

    ``tbot.web`` depends on ``tbot.risk`` and the dependency may not run the
    other way, so the two cannot be one function. "A second, narrower spelling
    of the same idea is the defect that set was created to end" -- so they are
    pinned to each other here instead of being left to drift.
    """
    from tbot.web.api import _venue_parts

    for label in (None, "", "webull", "  Webull  ", "webull+simulator",
                  "webull->simulator", "a+b+c", "unknown"):
        assert venue_parts(label) == _venue_parts(label), label


# ================================================= 4. the legitimate cases
def test_a_simulator_position_can_no_longer_be_sold_by_the_simulator():
    """The fix must not break the path it was carved out of.

    Same book, same rules, same theta trigger -- the only difference is that
    the positions were opened by the broker that is now being asked to close
    them.
    """
    pf = _book_at("simulator")
    broker = SimulatedBroker(clock=THE_MORNING)
    eng = _engine(pf, broker, _snapshot(_quotes()))

    lines = eng._run_exits(THE_MORNING, marks=_marks(),
                           snapshot=_snapshot(_quotes()))

    assert len(broker.reconcile()) == 3, "the simulator refused its own positions"
    assert not any("REFUSED" in a_line for a_line in lines)
    assert pf.open_positions == [], "the three did not close"


def test_a_webull_position_can_no_longer_be_sold_by_webull():
    """Venue-to-venue, the case the whole interlock exists to keep working."""
    pf = _book_at("webull")
    broker = _WebullShaped(clock=THE_MORNING)
    eng = _engine(pf, broker, _snapshot(_quotes()))

    lines = eng._run_exits(THE_MORNING, marks=_marks(),
                           snapshot=_snapshot(_quotes()))

    assert len(broker.reconcile()) == 3
    assert not any("REFUSED" in a_line for a_line in lines)
    assert pf.open_positions == []
    # And the closes are stamped with the venue that made them.
    for order in broker.reconcile():
        assert order.venue == "webull"


def test_an_entry_adds_to_a_position_held_at_another_venue():
    """A new position opens wherever it fills; a *second* buy need not.

    Buying two more contracts at the simulator against three already held at
    Webull is the branch that used to produce a ``"webull+simulator"`` label
    and a weighted-average cost struck across two books.
    """
    occ, qty, paid, sold = ORPHANS[2]
    pf = _book_at("webull", cash=5000.0)
    # Tighter than the exit fixture, because R3 caps the spread at 5% of mid
    # and a candidate the risk rules refuse first would prove nothing here.
    q = _quote(occ, bid=sold, ask=sold + 0.02)
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                         limit_price=sold + 0.02, submitted_at=THE_MORNING,
                         profit_target=200.0)
    broker = SimulatedBroker(clock=THE_MORNING)
    eng = _engine(pf, broker, _snapshot(_quotes()),
                  propose=lambda *_: [intent],
                  # R2 caps a POSITION at min(25% of the float, max_cost_per_contract)
                  # since the capital ledger; three held contracts plus this one are a
                  # $262+ position on a $250 ceiling, which would refuse the candidate
                  # before the venue gate this test is about. The ceiling is not its
                  # subject, so it is lifted.
                  config={**load_config(env={}), "max_cost_per_contract": 1000.0},
                  # Nothing to exit, so only the entry path can move the book.
                  exit_rules=None)

    result = eng.tick(THE_MORNING)

    # The candidate was priced and gated -- so the entry loop really was
    # reached, and this is the entry gate refusing rather than an earlier
    # return standing in for it.
    assert result.candidates == 1
    assert result.decisions and result.decisions[0].allowed, (
        "the risk rules refused it first, so the venue gate proves nothing")
    assert broker.reconcile() == [], "the entry reached the broker"
    assert pf.positions[occ].quantity == qty
    assert pf.positions[occ].venue == "webull"
    assert pf.positions[occ].avg_cost == pytest.approx(paid)
    # Two sentences now name this contract: the once-a-cycle interlock and the
    # entry path's own refusal. The second is what this test is about.
    named = [e for e in result.errors if "VENUE MISMATCH" in e and occ in e]
    assert len(named) == 2, named


# ================================= 5. the discovery path, which also books
def test_a_discovered_fill_from_another_venue_is_booked_into_the_wrong_book():
    """``_book_discovered`` writes through the same ``apply_fill``.

    Refused *before* ``apply_fill`` rather than by catching what it raises: a
    raise mid-batch would take the discovery stage down and leave the
    remaining orders unexamined, which is the reasoning that already put the
    uncovered-short and naive-timestamp refusals in ``_unbookable``.
    """
    occ, qty, _paid, sold = ORPHANS[0]
    pf = _book_at("webull")
    q = _quote(occ, bid=sold, ask=sold + 0.06)
    stray = PlacedOrder(
        order_id="stray-1", idempotency_key="stray-1",
        status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=q, side=Side.SELL)], quantity=qty,
                           limit_price=sold, submitted_at=THE_MORNING),
        submitted_at=THE_MORNING,
        fills=[Fill(occ_symbol=occ, quantity=-qty, price=sold, fees=0.05,
                    filled_at=THE_MORNING, venue="simulator")],
        venue="simulator")
    eng = _engine(pf, SimulatedBroker(clock=THE_MORNING),
                  _snapshot(_quotes()), exit_rules=None)
    from tbot.engine import CycleResult
    from tbot.ops.health import Level

    result = CycleResult(at=THE_MORNING, level=Level.L4_FULL, market_open=True)
    eng._book_discovered([stray], result, THE_MORNING, _snapshot(_quotes()))

    assert pf.positions[occ].quantity == qty, "the stray fill was booked"
    assert any("NOT booked" in d and "webull" in d for d in result.discovered)
    assert result.discovered and result.discovered[0] in result.errors


# ======================================== 6. the broker that lies about itself
class _LiesAboutItsVenue(SimulatedBroker):
    """Names itself Webull and stamps its fills ``simulator``.

    Not a hypothetical shape: it is precisely the state a half-applied config
    change leaves behind, and it is the reason the interlock is three gates and
    not one. The pre-submit check reads ``broker.venue`` and passes; the book
    reads the fill and refuses.
    """

    venue = "webull"

    def submit(self, intent, idempotency_key):
        from dataclasses import replace as _replace

        order = super().submit(intent, idempotency_key)
        return _replace(
            order,
            fills=[_replace(f, venue="simulator") for f in order.fills])


def test_a_broker_that_lies_about_its_venue_gets_past_the_only_gate(caplog):
    """One gate is a single point of failure.

    The submit-time check believes ``broker.venue``. If that is the only thing
    standing between a book and a phantom close, a broker whose name and whose
    fills disagree writes one anyway.
    """
    pf = _book_at("webull")
    broker = _LiesAboutItsVenue(clock=THE_MORNING)
    eng = _engine(pf, broker, _snapshot(_quotes()))

    with caplog.at_level(logging.ERROR):
        lines = eng._run_exits(THE_MORNING, marks=_marks(),
                               snapshot=_snapshot(_quotes()))

    # The order did reach the broker -- that is the point of the test.
    assert len(broker.reconcile()) == 3
    # And not one of them was booked.
    assert len(pf.open_positions) == 3
    for occ, qty, _paid, _sold in ORPHANS:
        assert pf.positions[occ].quantity == qty
        assert pf.positions[occ].venue == "webull"
    assert pf.realised_pnl == 0.0
    assert any("NOT booked" in a_line for a_line in lines)
    # Durable, through the drain `exit_findings` provides for a path that has
    # no CycleResult of its own.
    findings = eng.exit_findings()
    assert len(findings) == 3
    assert all("VENUE MISMATCH" in f for f in findings)
    # Drained, not copied: one event reported once.
    assert eng.exit_findings() == []
