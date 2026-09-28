"""The readiness gate read net P&L 6.8x too high, in the loosening direction.

`_readiness_view` built its trade list from the resolved reflections and took
each trade's money from `outcome.realised_pnl`. That field is read off
`Position.realised`, which is **one pool for the whole contract**, so three lots
of `TSLA260928C00390000` bought a minute apart each booked the position's entire
+$241.00.

Measured read-only on the live store 2026-09-19:

* `~/.trading-bot/lessons.json` -- 16 resolved rows summing to **$714.00**,
  with `TSLA260928C00390000` appearing three times at $241.00 each
* `/api/learning` -- `trades 16, win_rate 0.375, net_after_costs 711.95,
  wilson_low 0.1848, breakeven 0.1491, margin +0.0357, trading_days 7`
* `load_round_trips` -- **13** FIFO round trips, 0 orphans, net **$103.95**
* `/api/pnl` -- `trades 13, wins 4, gross 105.0, fees 1.0493, net 103.95`
* `/api/account` -- equity **$1,103.9507** against a $1,000 float

The ledger and the account agree to the cent. The gate was the outlier, and it
is the component that decides whether this bot may trade a funded account.

After the join, on the same store: 13 trades, 4 trading days, 30.77%,
net $103.95, max drawdown 18.95%, wilson_low 12.68%, breakeven 25.30% -- and a
**third failure appears**, "Wilson lower bound 12.7% does not clear the 25.3%
breakeven win rate", which the gate previously believed it passed. Judged on the
recorded-fill tier alone, as it now is: 12 trades, 3 days, 33.3%, net $169.03,
breakeven 19.5%, wilson_low 13.8% -- the same Wilson failure.

Both halves of that are true and both are reported: the point-estimate margin
gets BETTER while the gate starts FAILING a test it used to pass.

Every test here is named after the specific way that goes wrong.
"""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.learning.loop import LearningLoop
from tbot.learning.reflection import Outcome, Reflection
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage.db import connect, migrate
from tbot.storage.ledger_join import join_round_trips, tier_of
from tbot.storage.roundtrips import load_round_trips, pnl_summary
from tbot.storage.trades import record_order
from tbot.web.api import DashboardState, _readiness_view, create_app
from tests.test_risk_rules import TRADING_TS, quote

OCC = "TSLA260928C00390000"
"""The contract that was bought three times in one minute on the live book."""

FEES = 0.05


def _fill(conn, *, occ, key, qty, price, at, venue="webull"):
    """One filled order in the ledger, filed under `key`.

    ``idempotency_key`` is the join: ``app.py`` records the lesson as
    ``decision_id=order.idempotency_key`` (app.py:1205) and ``record_order``
    writes that same string into ``order_events.idempotency_key``
    (storage/trades.py:129). Nothing else has to line up, and no schema change
    was needed to make it line up.
    """
    record_order(conn, PlacedOrder(
        order_id=f"{venue}-{key}", idempotency_key=key,
        status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)],
                           quantity=abs(qty), limit_price=price,
                           submitted_at=TRADING_TS, profit_target=1000.0),
        submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=occ, quantity=qty, price=price, fees=FEES,
                    filled_at=at, venue=venue)],
        venue=venue))


def _reflection(did, *, realised, fees=FEES * 2, at, provisional=False,
                impaired=False, friction=4.0, carried_by="mean_reversion",
                venue="webull"):
    """One resolved lesson, shaped exactly as `LearningLoop.save` writes it."""
    return Reflection(
        decision_id=did, resolved_at=at + dt.timedelta(minutes=70),
        direction="up", event_class="opening_drive",
        sources=("chart", "data"), venue=venue,
        outcome=Outcome(realised_pnl=realised, friction=friction, fees=fees,
                        holding_s=3600.0, benchmark_move=0.01),
        lesson="", provisional=provisional, impaired=impaired,
        carried_by=carried_by)


def _state(conn, reflections, entries, *, capital=1000.0):
    loop = LearningLoop()
    loop.reflections.resolved.extend(reflections)
    for did, at in entries.items():
        loop._entry[did] = {"at": at, "price": 1.0, "spot": 361.67,
                            "confidence": 0.55, "occ": OCC, "quantity": 1,
                            "friction": 4.0}
    return DashboardState(config={"capital": capital, "symbol": "TSLA",
                                  "dry_run": True},
                          learning_loop=loop, conn=conn)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _three_lots(conn, *, venue="webull"):
    """One contract bought three times before any lot is sold, then sold out.

    The live shape: bought at 1.96, 2.07 and 2.04 one minute apart, sold at
    2.75, 3.00 and 2.85. FIFO pairs them lot by lot, so the three round trips
    are +$74.92, +$88.92 and +$76.92 net of fees -- $240.75 in total, which is
    the position's whole realised pool, booked **once**.
    """
    base = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)
    dids = []
    for i, px in enumerate((1.96, 2.07, 2.04)):
        did = f"entry|2026-09-18|{OCC}:buy:1|1|{px:.2f}#0"
        dids.append(did)
        _fill(conn, occ=OCC, key=did, qty=1, price=px,
              at=base + dt.timedelta(minutes=i), venue=venue)
    for i, px in enumerate((2.75, 3.00, 2.85)):
        _fill(conn, occ=OCC, key=f"exit|{i}", qty=-1, price=px,
              at=base + dt.timedelta(hours=1, minutes=i), venue=venue)
    return dids, base


# --------------------------------------------------------------------------
def test_three_lots_of_one_contract_do_not_book_the_position_three_times(
        ledger):
    """The defect at the size it actually occurred: $241.00 booked three times.

    Each reflection carries the CONTRACT'S cumulative $240.75, exactly as the
    live log does. The gate must report the pool once.
    """
    dids, base = _three_lots(ledger)
    pool = 240.75
    refl = [_reflection(d, realised=pool + FEES * 2, at=base) for d in dids]
    v = _readiness_view(_state(ledger, refl, {d: base for d in dids}))

    trips, _ = load_round_trips(ledger)
    assert len(trips) == 3
    assert v["trades"] == 3
    # Once, not three times. The old path returned 3 x 240.75 = 722.25.
    assert v["net_after_costs"] == pytest.approx(round(sum(t.net for t in trips), 2))
    assert v["net_after_costs"] < 300.0
    assert v["money_source"] == "ledger"


def test_the_readiness_gate_and_the_pnl_panel_agree_to_the_cent(ledger):
    """Two panels on one dashboard, the same trades, and one true answer.

    When the gate and `/api/pnl` describe the SAME population -- one venue,
    every trip vouched for by a usable priced reflection -- they must agree to
    the cent. Before the join they differed by $618.00 on the live store and
    neither cited the other.
    """
    dids, base = _three_lots(ledger)
    refl = [_reflection(d, realised=240.75 + FEES * 2, at=base) for d in dids]
    v = _readiness_view(_state(ledger, refl, {d: base for d in dids}))

    trips, _ = load_round_trips(ledger)
    summary = pnl_summary(trips, now=dt.datetime(2026, 9, 19, 20, tzinfo=dt.UTC))
    assert v["net_after_costs"] == summary["all_time"]["net"]
    assert v["trades"] == summary["all_time"]["trades"]
    assert v["reconciles_with_pnl"] is True


def test_an_impaired_reflection_still_excludes_its_round_trip(ledger):
    """The filtering the ledger must not be allowed to wash away.

    A naive swap to `load_round_trips` takes the money AND the population from
    the ledger, which has no idea the system was degraded when a trade was
    taken. "Periods when the system was degraded are excluded" lives only on
    the reflection, so the reflections stay the judge of WHICH trades count.
    """
    dids, base = _three_lots(ledger)
    refl = [_reflection(dids[0], realised=240.75 + FEES * 2, at=base,
                        impaired=True),
            _reflection(dids[1], realised=240.75 + FEES * 2, at=base),
            _reflection(dids[2], realised=240.75 + FEES * 2, at=base,
                        provisional=True)]
    v = _readiness_view(_state(ledger, refl, {d: base for d in dids}))

    assert v["trades"] == 1, "a degraded or provisional grade re-entered the gate"
    assert v["unusable"] == 2
    # And the panel says why it no longer matches /api/pnl. Two of the three
    # recorded round trips are in the ledger and vouched for by nothing.
    assert v["reconciles_with_pnl"] is False
    assert any("no usable, priced reflection" in n for n in v["notes"])
    assert any("2 further recorded round trip" in n for n in v["notes"])
    assert any("3 recorded round trip" in n for n in v["notes"])


def test_an_unledgered_lesson_is_never_counted_at_a_number_nothing_can_check(
        ledger):
    """Three live lessons have no round trip in this ledger.

    They are real simulator trades from a store replaced on 2026-09-14 and they
    survive in `tbot.sqlite3.bak-pre-webull-20260914T033517`. Keeping them
    re-imports the defect -- their money would still come from the cumulative
    field. Dropping them silently hides a disagreement between two stores. So
    they are excluded, counted, and NAMED.
    """
    dids, base = _three_lots(ledger)
    ghost = "entry|2026-09-09|TSLA260911C00382500:buy:1|1|2.83#0"
    refl = [_reflection(d, realised=240.75 + FEES * 2, at=base) for d in dids]
    refl.append(_reflection(ghost, realised=126.66, at=base))
    v = _readiness_view(_state(ledger, refl,
                               {d: base for d in [*dids, ghost]}))

    assert v["trades"] == 3
    assert v["unledgered"] == [ghost]
    assert any(ghost in n for n in v["notes"]), "the id was not named"
    # The two panels still describe the same ROUND TRIPS -- all three recorded
    # trips in this ledger, at one tier -- so they reconcile. The ghost is a
    # lesson with no trip at all: it is a disagreement between two STORES, and
    # it is reported as one rather than being folded into a claim about
    # whether the two money panels match.
    assert v["reconciles_with_pnl"] is True
    trips, _ = load_round_trips(ledger)
    summary = pnl_summary(trips, now=dt.datetime(2026, 9, 19, 20, tzinfo=dt.UTC))
    assert v["net_after_costs"] == summary["all_time"]["net"]


def test_a_simulator_round_trip_is_never_added_to_a_venue_headline(ledger):
    """`+$103.95` is one simulator trip at -$65.08 beside twelve at +$169.03.

    "Data provenance travels with every result and tiers are never blended."
    The gate decides whether real money moves, so it is judged on round trips
    that a real venue filled -- and the simulated tier is reported beside it,
    never added into it.
    """
    dids, base = _three_lots(ledger)
    sim_did = "entry|2026-09-14|TSLA260916C00385000:buy:1|1|1.22#0"
    sim_at = base - dt.timedelta(days=2)
    _fill(ledger, occ="TSLA260916C00385000", key=sim_did, qty=1, price=1.22,
          at=sim_at, venue="simulator")
    _fill(ledger, occ="TSLA260916C00385000", key="sim-exit", qty=-1, price=0.57,
          at=sim_at + dt.timedelta(hours=1), venue="simulator")

    refl = [_reflection(d, realised=240.75 + FEES * 2, at=base) for d in dids]
    refl.append(_reflection(sim_did, realised=-65.0, at=sim_at,
                            venue="simulator"))
    v = _readiness_view(_state(ledger, refl,
                               {d: base for d in [*dids, sim_did]}))

    assert v["tier"] == "recorded"
    assert v["trades"] == 3, "a simulator round trip entered the headline"
    tiers = {t["tier"]: t for t in v["tiers"]}
    assert set(tiers) == {"recorded", "simulated"}
    assert tiers["simulated"]["trades"] == 1
    assert tiers["simulated"]["judged"] is False
    assert tiers["recorded"]["judged"] is True
    # The headline is the recorded tier alone, and the two never sum.
    assert v["net_after_costs"] == tiers["recorded"]["net"]
    assert v["net_after_costs"] != round(
        tiers["recorded"]["net"] + tiers["simulated"]["net"], 2)
    assert any("never added" in n for n in v["notes"])

    # `/api/pnl` holds the simulator apart too, so the two panels now describe
    # ONE population and agree to the cent. Before T3 the gate judged the
    # recorded tier while the headline summed both, and the dashboard carried
    # two numbers that disagreed with no explanation.
    trips, _ = load_round_trips(ledger)
    summary = pnl_summary(trips, now=dt.datetime(2026, 9, 19, 20, tzinfo=dt.UTC))
    assert summary["all_time"]["tier"] == "recorded"
    assert summary["all_time"]["held_apart"] == ["simulated"]
    assert v["net_after_costs"] == summary["all_time"]["net"]
    assert v["trades"] == summary["all_time"]["trades"]
    assert v["reconciles_with_pnl"] is True
    # And the mandate book's total still exists, under a name that says what it
    # is. Rule M: this ledger holds Webull fills, so it is a real desk's, and
    # the simulated trip is listed beside the total (`not_counted`) and never
    # added to it -- the book the account reconciles to did not book it.
    book = summary["all_time"]["book_total"]
    assert book["net"] == tiers["recorded"]["net"]
    assert book["tiers"] == 1
    assert book["not_counted"]["net"] == tiers["simulated"]["net"]
    assert book["not_counted"]["tiers"] == ["simulated"]


def test_a_round_trip_whose_halves_ran_at_two_venues_is_its_own_tier(ledger):
    """Naming one venue would be a false statement about the other half."""
    did = "entry|2026-09-18|X:buy:1|1|1.00#0"
    at = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)
    _fill(ledger, occ=OCC, key=did, qty=1, price=1.00, at=at, venue="simulator")
    _fill(ledger, occ=OCC, key="x-exit", qty=-1, price=1.50,
          at=at + dt.timedelta(hours=1), venue="webull")

    trips, _ = load_round_trips(ledger)
    assert tier_of(trips[0]) == "mixed"
    v = _readiness_view(_state(ledger, [_reflection(did, realised=50.0, at=at)],
                               {did: at}))
    assert v["trades"] == 0
    assert {t["tier"] for t in v["tiers"]} == {"mixed"}


def test_the_equity_curve_is_ordered_by_when_the_money_moved(ledger):
    """Drawdown is read off the order the trades are handed over in.

    `assess_readiness` walks `trades` as given to build the equity curve, so the
    order is the measurement. Handed the live thirteen in the order the settle
    loop graded them, maximum drawdown reads **17.74%**; ordered by `closed_at`,
    which is when the account's equity actually changed, it reads **18.95%**.
    Understated, and understated is the loosening direction on a drawdown limit.

    A review could not reproduce the 17.74%, so here is the exact recipe --
    measured read-only on the live store 2026-09-19. "Reflection order" is the
    order the rows appear in `resolved[]` in `~/.trading-bot/lessons.json`, NOT
    the order `load_round_trips` returns. Join those sixteen resolved rows to
    the ledger, keep the thirteen that join, and over that same set::

        reflection order (resolved[] as written) : 17.74%
        sorted by opened_at                      : 17.74%
        sorted by closed_at                      : 18.95%
        `load_round_trips` order                 : 18.95%

    Ledger order happens to agree with `closed_at` on this store, which is why
    checking it looks like a no-op. On the recorded tier alone -- the twelve
    this gate now judges -- it is 11.23% in reflection order against 12.44%
    ordered.
    """
    at = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)
    # Two trips. The LOSS closes first; the reflections are graded the other way
    # round, which is exactly what a restart's bulk settle produces.
    _fill(ledger, occ=OCC, key="loss-in", qty=1, price=3.00, at=at)
    _fill(ledger, occ=OCC, key="loss-out", qty=-1, price=1.00,
          at=at + dt.timedelta(minutes=10))
    _fill(ledger, occ="TSLA260928C00400000", key="win-in", qty=1, price=1.00,
          at=at + dt.timedelta(minutes=20))
    _fill(ledger, occ="TSLA260928C00400000", key="win-out", qty=-1, price=4.00,
          at=at + dt.timedelta(minutes=30))

    # Graded win-first, loss-second: the wrong curve would never dip.
    refl = [_reflection("win-in", realised=300.0, at=at),
            _reflection("loss-in", realised=-200.0, at=at)]
    v = _readiness_view(_state(ledger, refl,
                               {"win-in": at, "loss-in": at}, capital=1000.0))
    assert v["trades"] == 2
    # $1,000 -> $799.90 -> $1,099.80. The dip is real and must be measured.
    assert v["max_drawdown"] == pytest.approx(0.2001, abs=5e-4)


def test_the_gate_never_blanks_when_there_is_no_ledger():
    """A verdict that can break is a panel that explains nothing.

    With no store attached the money still comes from the reflections, because
    there is nothing truer to return -- but `money_source` and `notes` say so,
    rather than publishing a contract-cumulative figure as though it were the
    trade's own result.
    """
    at = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)
    refl = [_reflection("a", realised=100.0, at=at)]
    state = _state(None, refl, {"a": at})
    v = _readiness_view(state)
    assert v["trades"] == 1
    assert v["money_source"] == "reflections"
    assert v["tier"] is None
    assert v["reconciles_with_pnl"] is False
    assert any("no trade ledger is attached" in n for n in v["notes"])


def test_the_join_key_is_the_decision_id_itself(ledger):
    """No schema change was needed, and this pins the reason.

    `decision_id` IS `order.idempotency_key`. If either side stops writing it,
    the join silently returns nothing and the gate quietly falls back to the
    inflated figure -- so the identity is asserted rather than assumed.
    """
    dids, _base = _three_lots(ledger)
    join = join_round_trips(ledger)
    assert join.available is True
    assert set(join.by_decision) == set(dids)
    assert join.unkeyed == []
    assert join.orphans == []


def test_the_readiness_verdict_survives_an_unreadable_ledger(tmp_path):
    """A cycle never raises, and neither does the panel that explains it."""

    class Exploding:
        def execute(self, *_a, **_k):
            raise RuntimeError("torn row")

    join = join_round_trips(Exploding())
    assert join.available is False
    at = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)
    v = _readiness_view(_state(Exploding(), [_reflection("a", realised=10.0,
                                                         at=at)], {"a": at}))
    assert v["money_source"] == "reflections"
    assert v["trades"] == 1


def test_the_learning_endpoint_serves_the_tier_split(ledger):
    """Computed and served, because a split nobody can fetch is not a split."""
    dids, base = _three_lots(ledger)
    refl = [_reflection(d, realised=240.75 + FEES * 2, at=base) for d in dids]
    app = create_app(_state(ledger, refl, {d: base for d in dids}))
    body = TestClient(app).get("/api/learning").json()["readiness"]
    assert body["tier"] == "recorded"
    assert body["money_source"] == "ledger"
    assert [t["tier"] for t in body["tiers"]] == ["recorded"]
    assert body["ledger_trips"] == 3
