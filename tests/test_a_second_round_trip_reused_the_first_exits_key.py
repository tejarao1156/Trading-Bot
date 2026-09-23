"""A second round trip in one session reused the first round trip's exit key.

``Engine._idempotency_key`` built an exit's key from
``exit|{market date}|{legs}|{quantity}|{limit}#{attempt}`` and nothing that
identified the position being closed. ``_attempt_settled`` advances the attempt
only for an order that finished with no fills, so a *filled* exit keeps its
key for the rest of the session -- correctly, for the position it closed.

Then the contract is bought again (a profitable close has no cooling-off) and
the exit fires at the same quantity and the same cent. The key repeats.
``broker.submit`` returns the morning's FILLED order from its cache and places
nothing, ``apply_order`` finds ``{key}:0`` already booked and applies nothing,
``_exit_outcome`` says "closed" because the order has fills, and
``_count_the_non_fill`` clears the EXIT NOT FILLING counter for the same
reason. A triggered stop was never sent, the log said it closed, and the alarm
that exists for exactly this was switched off. Reproduced by three refuters on
2026-09-22 (BLIND-RUN-A survivors 1 and 21) through ``SimulatedBroker``; the
same in-process cache sits in ``WebullBroker.submit``.
"""
import datetime as dt

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage.db import connect, migrate
from tbot.storage.trades import rebuild_portfolio, record_order
from tests.test_exits_and_marks import HELD, NOW, _book, _engine, _snap
from tests.test_risk_rules import quote

# The stop from `test_a_corrected_stop_is_offered_at_a_limit_that_can_fill`:
# entered at $2.28, corrected mark $1.059, limit $1.00, fills at $1.009.
CORRECTED = 1.059


def _q():
    return quote(occ_symbol=HELD, expiry=dt.date(2026, 9, 18),
                 bid=2.15, ask=2.25, delta=0.30071118, theta=-0.6)


class _Recording(SimulatedBroker):
    """The simulator, remembering every key it was handed."""

    def __init__(self, **kw):
        super().__init__(corrected_marks=lambda: {HELD: CORRECTED}, **kw)
        self.keys: list[str] = []

    def submit(self, intent, idempotency_key):
        self.keys.append(idempotency_key)
        return super().submit(intent, idempotency_key)


def test_a_second_round_trip_reused_the_first_exits_key():
    pf = _book()
    broker = _Recording(clock=NOW)
    eng = _engine(pf, _snap([_q()]), broker=broker)

    first = eng._run_exits(NOW, marks={HELD: CORRECTED}, snapshot=_snap([_q()]))
    assert "[closed]" in first[0], first
    assert not pf.open_positions

    # Bought back five minutes later at a different price, under its own key.
    again = NOW + dt.timedelta(minutes=5)
    pf.apply_fill(Fill(occ_symbol=HELD, quantity=1, price=2.40, fees=0.04,
                       filled_at=again, spread_at_fill=0.10),
                  fill_key=f"entry-again:{HELD}")
    assert pf.positions[HELD].quantity == 1

    later = NOW + dt.timedelta(minutes=10)
    second = eng._run_exits(later, marks={HELD: CORRECTED},
                            snapshot=_snap([_q()], later))
    assert second and "stop" in second[0], second

    assert len(set(broker.keys)) == 2, (
        f"the second round trip's exit reused the first's key {broker.keys}, "
        "so the broker handed back the morning's filled order and sent nothing")
    assert not pf.open_positions, (
        f"the stop reported {second[0]!r} and the position is still open")


def _ledger_holding_the_entry(tmp_path, opened: dt.datetime):
    """A ledger holding one opening fill at ``opened``, spelled as given."""
    ledger = connect(tmp_path / "tbot.sqlite3")
    migrate(ledger)
    entry = PlacedOrder(
        order_id="sim-entry", idempotency_key="entry|2026-09-14|x|1|2.28#0",
        status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=_q(), side=Side.BUY)],
                           quantity=1, limit_price=2.28, submitted_at=opened),
        submitted_at=opened,
        fills=[Fill(occ_symbol=HELD, quantity=1, price=2.28, fees=0.04,
                    filled_at=opened, spread_at_fill=0.10)])
    assert record_order(ledger, entry)
    return ledger


def _exit_keys(pf, at: dt.datetime) -> list[str]:
    """The keys a freshly started engine hands the venue for this book's exit."""
    broker = _Recording(clock=at)
    _engine(pf, _snap([_q()], at), broker=broker)._run_exits(
        at, marks={HELD: CORRECTED}, snapshot=_snap([_q()], at))
    return broker.keys


def test_the_exit_key_is_the_same_after_a_restart(tmp_path):
    """The other direction: the round trip's identity must survive a replay.

    The key's whole job across a restart is that a re-proposal after a crash
    between submit and record reuses the key the lost order carried, so the
    venue returns that order instead of placing a second sell. An identity that
    changed on replay would turn a restart into a duplicate exit.

    The restarted process proposes the exit a minute *later* than the one that
    crashed -- a restart is never instantaneous -- in the same session at the
    same limit. Run at the same instant on both sides, an identity taken from
    the clock or the cycle time (``round_trip=now``) matched itself and this
    test passed with that defect in place (review of A-1, mutation M6).
    """
    ledger = _ledger_holding_the_entry(tmp_path, NOW - dt.timedelta(hours=1))
    try:
        live = _exit_keys(_book(), NOW)

        replayed = rebuild_portfolio(ledger, 500.0)
        assert replayed.positions[HELD].quantity == 1
        booted = _exit_keys(replayed, NOW + dt.timedelta(minutes=1))

        assert len(live) == 1 and live == booted, (
            f"the replayed book keyed the exit {booted} for the position the "
            f"crashed process sent under {live}, so a restart could place a "
            "second sell")
    finally:
        ledger.close()


def test_a_zone_spelled_differently_on_replay_changed_the_exit_key(tmp_path):
    """One instant, two spellings: the key must not see the difference.

    ``Portfolio.apply_fill`` takes ``opened_at`` from the opening fill's
    ``filled_at`` exactly as the fill spelled it, and the ledger stores and
    returns that offset unchanged (``fill.filled_at.isoformat()`` in,
    ``fromisoformat`` out). The live book here opened on a fill stamped in
    Eastern; the ledger row for the same fill is stamped in UTC, as any writer
    that normalises would leave it. Keyed on the raw ``isoformat()`` the two are
    different strings for one position, and a restart would send a second
    sell. The same-offset restart test cannot see this (review of A-1, M8).
    """
    opened = NOW - dt.timedelta(hours=1)
    ledger = _ledger_holding_the_entry(tmp_path, opened.astimezone(dt.UTC))
    try:
        live_book = _book(at=opened)
        replayed = rebuild_portfolio(ledger, 500.0)
        was, now_held = (live_book.positions[HELD].opened_at,
                         replayed.positions[HELD].opened_at)
        assert was == now_held and was.utcoffset() != now_held.utcoffset(), (
            "the fixture no longer spells one instant in two zones")

        live = _exit_keys(live_book, NOW)
        booted = _exit_keys(replayed, NOW + dt.timedelta(minutes=1))

        assert len(live) == 1 and live == booted, (
            f"the same opening instant in another zone keyed the exit {booted} "
            f"against {live}, so a restart could place a second sell")
    finally:
        ledger.close()


class _HandsBackABookedOrder:
    """A venue whose cache answers with an order this book already holds.

    What `SimulatedBroker.submit` and `WebullBroker.submit` both do for a key
    they have seen: return the original, place nothing.
    """

    venue = "simulator"
    last_health = None

    def __init__(self, old: PlacedOrder):
        self.old = old
        self.keys: list[str] = []

    def submit(self, intent, idempotency_key):
        self.keys.append(idempotency_key)
        return self.old

    def cancel(self, order_id):
        return self.old

    def set_cycle_budget(self, seconds):
        return None

    def reconcile(self):
        return []


def test_an_exit_that_booked_nothing_was_reported_closed():
    """Whatever the key, an exit that moved nothing is not a close."""
    pf = _book()
    sold_at = NOW - dt.timedelta(minutes=30)
    old_fill = Fill(occ_symbol=HELD, quantity=-1, price=1.01, fees=0.04,
                    filled_at=sold_at, spread_at_fill=0.10)
    pf.apply_fill(old_fill, fill_key="exit-this-morning:0")
    pf.apply_fill(Fill(occ_symbol=HELD, quantity=1, price=2.40, fees=0.04,
                       filled_at=NOW - dt.timedelta(minutes=20),
                       spread_at_fill=0.10), fill_key="entry-again:0")
    old = PlacedOrder(
        order_id="sim-old", idempotency_key="exit-this-morning",
        status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=_q(), side=Side.SELL)], quantity=1,
                           limit_price=1.00, submitted_at=sold_at),
        submitted_at=sold_at, fills=[old_fill])
    broker = _HandsBackABookedOrder(old)
    eng = _engine(pf, _snap([_q()]), broker=broker)

    lines = eng._run_exits(NOW, marks={HELD: CORRECTED}, snapshot=_snap([_q()]))

    assert pf.positions[HELD].quantity == 1
    assert "[closed]" not in lines[0], (
        f"nothing was booked and the exit said {lines[0]!r}")
    assert eng._unfilled_exit_cycles.get(HELD) == 1, (
        "the EXIT NOT FILLING counter was cleared by an order that moved "
        "nothing")

    eng._run_exits(NOW + dt.timedelta(minutes=1), marks={HELD: CORRECTED},
                   snapshot=_snap([_q()]))
    assert len(set(broker.keys)) == 2, (
        f"the spent key was offered again {broker.keys}; the next cycle must "
        "be a new decision so a real sell can go out")


def test_a_sell_the_book_refused_is_not_retried_as_a_collision():
    """The other direction: a fill the book would not take is not a collision.

    ``apply_order`` answers 0 for a fill it *refused* as well as for one it
    already held. A refused sell may be one the venue really executed, and
    retiring its key would send a second sell next cycle against a contract
    already sold -- a naked short. Only a fill already in the book counts.
    """
    pf = _book()
    naive = Fill(occ_symbol=HELD, quantity=-1, price=1.01, fees=0.04,
                 filled_at=NOW.replace(tzinfo=None), spread_at_fill=0.10)

    class _FillsNaive(_HandsBackABookedOrder):
        def submit(self, intent, idempotency_key):
            self.keys.append(idempotency_key)
            return PlacedOrder(
                order_id="sim-naive", idempotency_key=idempotency_key,
                status=OrderStatus.FILLED, intent=intent,
                submitted_at=NOW, fills=[naive])

    broker = _FillsNaive(None)
    eng = _engine(pf, _snap([_q()]), broker=broker)
    for minute in (0, 1):
        at = NOW + dt.timedelta(minutes=minute)
        lines = eng._run_exits(at, marks={HELD: CORRECTED},
                               snapshot=_snap([_q()], at))
        assert "NOT SENT" not in lines[0], lines

    assert len(set(broker.keys)) == 1, (
        f"a refused fill retired its key {broker.keys}, so a sell the venue "
        "may already have executed would be sent again")
