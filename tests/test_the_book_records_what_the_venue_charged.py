"""What the venue actually took, and what the book says it took.

Two findings, measured against the operator's own Webull statement and against
a copy of the live ledger on 2026-09-19. One was a real defect; one was not,
and is locked here so it cannot become one.

**The fee model was a third light.** Twenty-four Webull fills between
2026-09-15 and 2026-09-18 -- twelve buys, twelve sells, one contract each. Their
prices in this bot's own ledger sum to $1,306.00 bought and $1,476.00 sold, so
$170.00 gross, which is exactly the gross on the statement. The statement nets
$168.55, so the venue took **$1.45**. ``broker.fees`` charged **$0.9699**.
Understated by $0.4801 across 24 contracts: $0.020005 each.

**The cancelled orders were not missing.** The export carries 26 Cancelled rows
against 24 Filled, and the fear was that a cancelled order -- which moves no
money, so this would not be a bookkeeping error -- existed only at the venue. It
does not: the same live ledger holds exactly 26 ``order_events`` rows with
``event_type='cancelled'`` and ``venue='webull'``, each with the limit that was
offered, the quantity, the venue's own order id and the decision's metadata,
including the six sells that walked 0.54 -> 0.51 -> 0.51 -> 0.50 -> 0.44 -> 0.47
before the seventh filled at 0.42. The writer is wired and idempotent. Nothing
*reads* them back, which is a display gap in ``tbot.web`` and not a record gap,
so what is guarded here is the writer.
"""
import datetime as dt
import sqlite3

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.broker.fees import (
    MEASURED_VENUE_FEE_PER_CONTRACT,
    FeeBasis,
    schedule_for,
)
from tbot.broker.simulator import SimulatedBroker
from tbot.compute.timeto import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage.db import connect, migrate
from tbot.storage.roundtrips import order_details
from tbot.storage.trades import record_order
from tests.test_risk_rules import quote

# The 24 fills as the live ledger holds them.
MEASURED_BUYS = [0.81, 0.82, 1.46, 0.98, 0.82, 0.87, 1.52, 1.55, 1.59, 0.99,
                 0.64, 1.01]
MEASURED_SELLS = [0.42, 0.54, 1.08, 0.91, 0.75, 1.91, 0.49, 2.27, 0.64, 2.44,
                  2.36, 0.95]
SESSION = dt.date(2026, 9, 17)
VENUE_CHARGED = 1.45              # $170.00 gross - $168.55 net, from the statement
SCHEDULE_ONLY_CHARGED = 0.9699    # what this module charged for the same fills


def _bill(*, venue_fee: float | None = None) -> float:
    """Price the measured session exactly as a fill is priced.

    The account is commission-free, so ``commission=0.0`` is stated rather than
    left to the process-wide default: a test that read config would measure
    whatever an earlier test set.
    """
    sched = schedule_for(SESSION, commission=0.0, venue_fee=venue_fee)
    total = sched.buy_fees(len(MEASURED_BUYS))
    for price in MEASURED_SELLS:
        total += sched.sell_fees(1, price * 100.0)
    return total


# ------------------------------------------------------------------- the fee
def test_the_fee_model_is_not_a_third_light_of_what_the_venue_charged():
    """Regression, measured. The schedule alone charged $0.9699 for a session
    the venue billed $1.45 -- 33% light, all of it in the flattering direction,
    on the one number that is subtracted from cash.
    """
    assert _bill(venue_fee=0.0) == pytest.approx(SCHEDULE_ONLY_CHARGED, abs=0.001), \
        "the old, schedule-only bill, kept so the gap stays visible"
    assert _bill() == pytest.approx(VENUE_CHARGED, abs=0.01), \
        "the venue's own figure, within a cent"


def test_an_inferred_venue_fee_never_looks_like_a_read_one():
    """$1.45 is inferred from ONE account-level total across 24 fills, not read
    per fill. No response this system receives carries a per-fill fee at all, so
    the schedule has to carry the difference between the two in the open.
    """
    inferred = schedule_for(SESSION)
    assert inferred.basis is FeeBasis.VENUE_MEASURED
    assert inferred.venue_fee_per_contract == MEASURED_VENUE_FEE_PER_CONTRACT

    stated_free = schedule_for(SESSION, venue_fee=0.0)
    assert stated_free.basis is FeeBasis.SCHEDULE_ONLY
    assert stated_free.venue_fee_per_contract == 0.0


def test_saying_nothing_about_a_venue_does_not_price_it_as_free():
    """Unknown is not zero in this direction either. A caller that names no
    venue has said nothing; the one account ever measured paid $0.02 a contract
    beyond these rows, so that is what silence is priced at.
    """
    assert schedule_for(SESSION).venue_fee_per_contract > 0.0


def test_a_negative_venue_fee_is_refused():
    """The refusal a negative commission already gets: a cost model that accepts
    a negative cost is one bad value away from paying itself to trade.
    """
    with pytest.raises(ValueError):
        schedule_for(SESSION, venue_fee=-0.01)


def test_the_venue_charge_lands_on_both_sides_of_the_trade():
    """The measured book was balanced -- twelve buys, twelve sells -- so $0.02
    on both sides and $0.04 on sells alone fit it identically. Both sides is
    charged because it costs more on an unbalanced book, which is the only one
    of the two readings that cannot flatter a position still open.
    """
    charged = schedule_for(SESSION, commission=0.0)
    free = schedule_for(SESSION, commission=0.0, venue_fee=0.0)
    assert charged.buy_fees(1) - free.buy_fees(1) == pytest.approx(
        MEASURED_VENUE_FEE_PER_CONTRACT)
    assert charged.sell_fees(1, 100.0) - free.sell_fees(1, 100.0) == pytest.approx(
        MEASURED_VENUE_FEE_PER_CONTRACT)


# ----------------------------------------------------------- the fee's date
def _sell(submitted_at: dt.datetime) -> OrderIntent:
    return OrderIntent(
        legs=[Leg(quote=quote(), side=Side.SELL)], quantity=1,
        limit_price=1.00, submitted_at=submitted_at, profit_target=1000.0)


def test_the_simulator_prices_fees_on_the_eastern_date_never_the_utc_one():
    """Regression. ``schedule_for(ts.date())`` read the **UTC** date off a
    UTC-aware fill stamp, and from 20:00 Eastern the UTC date is already
    tomorrow. A sell filled at 20:30 ET on 31 December was therefore charged
    next year's FINRA rate -- which steps up every January -- a session early,
    on money that moved this year. The market's date is Eastern.

    Both stamps are written in **UTC**, because that is the shape the live path
    produces -- every clock in ``app`` and ``engine`` is ``datetime.now(dt.UTC)``
    -- and it is the only shape in which the defect appears. A stamp expressed
    in Eastern has the right ``.date()`` by accident, so a test written that way
    passes against the broken code and proves nothing.
    """
    broker = SimulatedBroker()
    morning = broker.submit(
        _sell(dt.datetime(2026, 12, 31, 15, 0, tzinfo=dt.UTC)), "morning")
    evening = broker.submit(   # 20:30 Eastern; 2027-01-01 in UTC
        _sell(dt.datetime(2027, 1, 1, 1, 30, tzinfo=dt.UTC)), "evening")

    assert morning.status is OrderStatus.FILLED
    assert evening.status is OrderStatus.FILLED
    assert evening.total_fees == pytest.approx(morning.total_fees), \
        "same session, same schedule; only the UTC date is a different year"


# ------------------------------------------------------- the cancelled orders
@pytest.fixture()
def ledger(tmp_path) -> sqlite3.Connection:
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _cancelled(key: str, limit: float) -> PlacedOrder:
    at = dt.datetime(2026, 9, 15, 10, 51, tzinfo=ET)
    return PlacedOrder(
        order_id="wb-" + key, idempotency_key=key,
        status=OrderStatus.CANCELLED,
        intent=OrderIntent(
            legs=[Leg(quote=quote(), side=Side.SELL)], quantity=1,
            limit_price=limit, submitted_at=at, profit_target=1000.0),
        submitted_at=at, venue="webull",
        venue_order_id="I5I8IURBQ6A716LQSJ4T5H9VCB")


def test_a_cancelled_order_is_recorded_not_only_a_filled_one(ledger):
    """Not a defect when it was checked, and locked here so it cannot become
    one. More than half of every order this bot has placed ended cancelled --
    26 against 24 filled -- and an order that moves no money is exactly the kind
    a writer keyed off fills would drop without anything looking wrong.
    """
    assert record_order(ledger, _cancelled("exit|1|0.54#0", 0.54))

    row = ledger.execute(
        "SELECT event_type, venue FROM order_events WHERE order_id = ?",
        ("wb-exit|1|0.54#0",)).fetchone()
    assert row["event_type"] == "cancelled"
    assert row["venue"] == "webull"

    detail = order_details(ledger)["wb-exit|1|0.54#0"]
    assert detail["status"] == "cancelled"
    assert detail["limit_price"] == pytest.approx(0.54), \
        "the limit that was offered is the whole reason to keep the row"
    assert detail["venue_order_id"] == "I5I8IURBQ6A716LQSJ4T5H9VCB"


def test_a_repriced_cancel_does_not_overwrite_the_one_before_it(ledger):
    """The repricing loop walks a limit a rung a minute -- 0.54, 0.51, 0.51,
    0.50, 0.44, 0.47 on 2026-09-15 before the fill at 0.42 -- so the record is
    only worth keeping if each rung survives the next. Every write is idempotent
    on the decision's own key, and that key carries the limit, so a retry of one
    rung collides and a new rung does not.
    """
    for i, limit in enumerate((0.54, 0.51, 0.50, 0.44, 0.47)):
        assert record_order(ledger, _cancelled(f"exit|{i}|{limit:.2f}#0", limit))
    assert record_order(ledger, _cancelled("exit|0|0.54#0", 0.54)), "a retry"

    n = ledger.execute(
        "SELECT COUNT(*) c FROM order_events WHERE event_type = 'cancelled'"
    ).fetchone()["c"]
    assert n == 5


def test_a_cancelled_order_books_no_money(ledger):
    """Display only. A cancelled order writes its event and no fill, because
    nothing executed -- the property that makes recording it safe at all.
    """
    record_order(ledger, _cancelled("exit|1|0.54#0", 0.54))
    assert ledger.execute("SELECT COUNT(*) c FROM fill").fetchone()["c"] == 0


def test_a_fill_still_reaches_the_ledger_beside_its_order(ledger):
    """The other half of the same guard: keeping cancels must not cost the
    filled path its fills.
    """
    at = dt.datetime(2026, 9, 15, 9, 54, tzinfo=ET)
    filled = PlacedOrder(
        order_id="wb-filled", idempotency_key="entry|1|0.81#0",
        status=OrderStatus.FILLED,
        intent=OrderIntent(
            legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
            limit_price=0.81, submitted_at=at, profit_target=1000.0),
        submitted_at=at,
        fills=[Fill(occ_symbol="TSLA260918C00380000", quantity=1, price=0.81,
                    fees=0.0575, filled_at=at, spread_at_fill=0.04,
                    venue="webull")],
        venue="webull")
    assert record_order(ledger, filled)
    assert ledger.execute("SELECT COUNT(*) c FROM fill").fetchone()["c"] == 1


def test_the_fee_basis_has_a_reader_and_reaches_the_page():
    """`FeeBasis` was stamped on every `FeeSchedule` and read by NOTHING in
    src/ -- "a component that is built, tested and never called is not a
    feature".

    It matters more here than most. The venue fee is INFERRED from a single
    account-level figure across 24 fills, not read per fill, and a number the
    operator holds against a brokerage statement has to say which it is.
    "Data provenance travels with every result."
    """
    import pathlib

    from tbot.web.api import _fee_basis_now

    got = _fee_basis_now()
    assert got["basis"], "the fee basis is not being read at all"
    assert got["measured"] is True, (
        "the Webull fee is a measured constant; reporting it as schedule-only "
        "would understate the provenance as well as the cost")
    assert "INFERRED" in got["note"], (
        "the note must say the figure is inferred rather than read per fill")

    api = pathlib.Path("src/tbot/web/api.py").read_text()
    assert '"fee_basis"' in api, "the basis is computed and never served"
    page = pathlib.Path("src/tbot/web/static/index.html").read_text()
    assert "fee_basis" in page, (
        "the basis is served and rendered by nobody -- the same failure one "
        "layer up")


def test_saying_nothing_about_the_fee_charges_it_rather_than_assuming_free():
    """"Unknown is not zero", in the direction that costs rather than flatters.

    Omitting `venue_fee` does NOT mean "this venue is free" -- it applies the
    measured constant, and the basis says `venue_measured` so the page can say
    the figure was inferred. A venue genuinely known to charge nothing has to
    say `0.0` explicitly, which is a different claim and gets
    `schedule_only`.

    I asserted this the wrong way round first: that the default should be
    schedule-only. It should not. Defaulting to free is exactly the optimistic
    silent assumption the rule forbids, and it is how the fee model came to be
    a third light in the first place.
    """
    import datetime as dt

    from tbot.broker.fees import FeeBasis, schedule_for

    day = dt.date(2026, 9, 18)

    default = schedule_for(day)
    assert default.basis == FeeBasis.VENUE_MEASURED
    assert default.venue_fee_per_contract > 0.0, (
        "saying nothing about the fee priced the trade as free")

    explicit_free = schedule_for(day, venue_fee=0.0)
    assert explicit_free.basis == FeeBasis.SCHEDULE_ONLY
    assert explicit_free.venue_fee_per_contract == 0.0
