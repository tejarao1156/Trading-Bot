"""Rule M: the $1,000 mandate is the Webull desk's book.

DESIGN-webull-only-trades-2026-09-28.md sections 2 and 3, build group G-M1.

The operator, verbatim: *"that's 65 minus 65 dollars can you remove that because
as we didn't do it here"*. The 14 Sep round trip (fill_ids 1 and 2) was written
by an unarmed process that booted with a flat book and ran the in-process
`SimulatedBroker` into the same store the Webull fills live in. It cost
-$65.08 against a mandate it never touched Webull for.

The rule under test: on a ledger that has ever recorded a fill at a real venue,
a fill counts toward the mandate if and only if its venue is not *positively*
simulated. Positive evidence for the money, never a whitelist: excluding a fill
removes money from the book, so only a fill proven to be the bot's own
counterparty may be dropped. A simulated fill is history -- never deleted,
never edited, never booked -- and a ledger that has never seen a real venue is
unchanged byte for byte.

Every test is named after the mistake it guards, and each was watched to fail
with that mistake reinstated.
"""
from __future__ import annotations

import ast
import datetime as dt
import logging
import sqlite3
from pathlib import Path

import pytest

from tbot.broker.base import VENUE_UNKNOWN, Fill, OrderStatus, PlacedOrder
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio, VenueMismatch
from tbot.storage.roundtrips import (
    CROSS_VENUE,
    MIXED,
    SIMULATED,
    RoundTrip,
    load_round_trips,
    pnl_summary,
    read_round_trips,
)
from tbot.storage.trades import load_fills, rebuild_portfolio
from tests.test_readiness_reads_the_ledger import (  # noqa: F401  (fixture)
    FEES,
    OCC,
    _fill,
    ledger,
)
from tests.test_risk_rules import TRADING_TS, quote

NOW = dt.datetime(2026, 9, 28, 20, tzinfo=dt.UTC)
SRC = Path(__file__).resolve().parents[1] / "src" / "tbot"

SIM_OCC = "TSLA260916C00385000"
OCC_A = "TSLA260925C00400000"
OCC_B = "TSLA260925C00402500"
OCC_C = "TSLA260925C00397500"


def _at(day: int, hour: int = 14, minute: int = 0) -> dt.datetime:
    return dt.datetime(2026, 9, day, hour, minute, tzinfo=dt.UTC)


def _sim_trip(conn, *, day=14, entry=1.22, exit_=0.57, occ=SIM_OCC, key="sim"):
    """The 14 Sep shape: bought and sold in five minutes at the simulator."""
    _fill(conn, occ=occ, key=f"{key}-in", qty=1, price=entry,
          at=_at(day, 13, 47), venue="simulator")
    _fill(conn, occ=occ, key=f"{key}-out", qty=-1, price=exit_,
          at=_at(day, 13, 52), venue="simulator")


def _webull_trip(conn, *, day, entry, exit_, occ=OCC, key, venue="webull"):
    _fill(conn, occ=occ, key=f"{key}-in", qty=1, price=entry,
          at=_at(day, 14, 0), venue=venue)
    _fill(conn, occ=occ, key=f"{key}-out", qty=-1, price=exit_,
          at=_at(day, 15, 0), venue=venue)


def _live_shaped(conn):
    """A ledger shaped like the live one: the simulator trip comes FIRST.

    Webull's two trips are +169.90 and -50.10 net of the 0.05 fees, so a
    Webull-only book ends at 1000 + 119.80 with its high (+169.90) reached after
    the simulator trip, which lost 65.10.
    """
    _sim_trip(conn, day=14)
    _webull_trip(conn, day=15, entry=1.00, exit_=2.70, occ=OCC, key="w1")
    _webull_trip(conn, day=17, entry=1.00, exit_=0.50, occ=OCC_A, key="w2")


def _webull_only(conn):
    _webull_trip(conn, day=15, entry=1.00, exit_=2.70, occ=OCC, key="w1")
    _webull_trip(conn, day=17, entry=1.00, exit_=0.50, occ=OCC_A, key="w2")


def _book(pf):
    return (round(pf.cash, 4), round(pf.reserve, 4),
            round(pf.float_equity(None), 4), round(pf.realised_pnl, 4),
            round(pf.fees_paid, 4),
            sorted((p.occ_symbol, p.quantity, p.venue) for p in pf.open_positions))


def _mandate_lines(caplog):
    return [r for r in caplog.records if r.getMessage().startswith("mandate:")]


def _fill_rows(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT * FROM fill ORDER BY fill_id").fetchall()]


def _webull_fill(occ=OCC, qty=1, price=1.0, venue="webull", at=None):
    return Fill(occ_symbol=occ, quantity=qty, price=price, fees=FEES,
                filled_at=at or _at(15), venue=venue)


# ----------------------------------------------------------------- T-M1
def test_a_simulated_trip_counted_against_the_webull_mandate(
        ledger, tmp_path, caplog):  # noqa: F811
    """cash, reserve and float equity equal a Webull-only replay of the same trips.

    The money alone cannot pin the replay's own exclusion: the live book refuses
    a simulated fill too (`SimulatedFillRefused`), so a replay that stopped
    excluding would still end at the right cash -- and print an ERROR for each
    simulated fill it then "skipped" on every boot for the life of the ledger.
    So this also pins the replay's own record: the two fills were excluded on
    purpose (counted, named), not refused (an ERROR).
    """
    _live_shaped(ledger)
    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        pf = rebuild_portfolio(ledger, 1000.0,
                               fills=load_fills(ledger, strict=True))
    assert pf.mandate_exclusion.fills == 2, "the replay did not count what it left out"
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR], (
        "the replay handed simulated fills to the book to refuse instead of "
        "excluding them: an ERROR on every boot")
    assert "2 simulated fill(s) recorded and not counted" in (
        _mandate_lines(caplog)[0].getMessage())

    from tbot.storage.db import connect, migrate
    only = connect(tmp_path / "webull-only.sqlite3")
    migrate(only)
    _webull_only(only)
    expected = rebuild_portfolio(only, 1000.0)

    assert pf.cash == pytest.approx(expected.cash)
    assert pf.reserve == pytest.approx(expected.reserve)
    assert pf.float_equity(None) == pytest.approx(expected.float_equity(None))
    # And the numbers are the ones worked out by hand, not only each other's.
    assert pf.cash == pytest.approx(1000.0 + 169.90 - 50.10)
    assert pf.reserve == pytest.approx(169.90)
    assert pf.float_equity(None) == pytest.approx(949.90)
    assert pf.realised_pnl == pytest.approx(120.0)


# ----------------------------------------------------------------- T-M2
def _writes_during(conn, work):
    """Run ``work`` and return (its result, every non-read the database was asked).

    An authorizer sees the statement before SQLite runs it, so an INSERT, UPDATE,
    DELETE, DROP or ALTER is caught even if it changes no row or is rolled back.
    """
    reads = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
             sqlite3.SQLITE_RECURSIVE}
    seen: list[tuple] = []

    def authorizer(action, arg1, arg2, _db, _trigger):
        if action in reads:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_PRAGMA and arg1 == "table_info" and arg2 is not None:
            return sqlite3.SQLITE_OK                    # `has_column`: a read
        seen.append((action, arg1, arg2))
        return sqlite3.SQLITE_OK

    conn.set_authorizer(authorizer)
    try:
        result = work()
    finally:
        conn.set_authorizer(None)
    return result, seen


def test_a_simulated_fill_was_deleted_to_remove_it(ledger):  # noqa: F811
    """Excluding a simulated fill is arithmetic. The ledger is never written to.

    The operator asked for the -$65.08 to stop counting, and the cheap way to
    make a number go away is `DELETE FROM fill`. Every path this group added --
    the replay, the round-trip pairing, the desk guard -- is run against a
    ledger holding two simulated fills, with the database asked to report any
    statement that is not a read. Rows, row order and the connection's own
    change counter must be identical afterwards.

    (The live half -- a simulated fill reaching a real desk's book -- is pinned
    by `test_a_webull_fill_that_lost_its_venue_label_was_quietly_excluded` and
    `test_a_flat_book_forgot_it_was_a_real_desk`. `Portfolio` holds no database
    handle, so a refusal there cannot touch the ledger and a test of it here
    could only pass; the engine books BEFORE it records, engine.py `tick`, so a
    refused fill is never written.)
    """
    from tbot.app import ledger_venues

    _live_shaped(ledger)
    before = _fill_rows(ledger)
    changes_before = ledger.total_changes
    assert len(before) == 6

    def every_path():
        fills = load_fills(ledger, strict=True)
        pf = rebuild_portfolio(ledger, 1000.0, fills=fills)
        rebuild_portfolio(ledger, 1000.0)                      # reads for itself
        trips, orphans = load_round_trips(ledger)
        read_round_trips(ledger)
        pnl_summary(trips, now=NOW)
        return pf, ledger_venues(ledger, fills=fills), trips, orphans

    (pf, venues, trips, _orphans), writes = _writes_during(ledger, every_path)

    assert pf.real_desk is True and venues and len(trips) == 3, (
        "the fixture no longer exercises the exclusion")
    assert writes == [], f"a replay or a reader wrote to the ledger: {writes}"
    assert ledger.total_changes == changes_before
    assert _fill_rows(ledger) == before, "a replay or a refusal touched the fill table"
    assert ledger.execute(
        "SELECT count(*) FROM fill WHERE venue = 'simulator'").fetchone()[0] == 2


# ----------------------------------------------------------------- T-M3
def test_excluding_a_simulated_fill_moved_the_float_without_saying_so(
        ledger, caplog):  # noqa: F811
    """A simulated LOSS after the high raises float equity; that is reported."""
    # The Webull winner reaches the high first; the simulator's loss comes after.
    _webull_trip(ledger, day=15, entry=1.00, exit_=2.70, occ=OCC, key="w1")
    _sim_trip(ledger, day=20)

    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        pf = rebuild_portfolio(ledger, 1000.0,
                               fills=load_fills(ledger, strict=True))

    ex = pf.mandate_exclusion
    assert ex.shift_float_equity == pytest.approx(65.10)
    assert ex.shift_cash == pytest.approx(65.10)
    assert ex.shift_reserve == pytest.approx(0.0)
    # The counted float equity really is higher than the whole-book rule's.
    assert pf.float_equity(None) == pytest.approx(1000.0)

    lines = _mandate_lines(caplog)
    assert len(lines) == 1
    assert "float equity +$65.10" in lines[0].getMessage()
    assert lines[0].levelno == logging.WARNING, (
        "the sizing basis moved and the line was not a warning")


def test_excluding_a_simulated_fill_before_the_high_moves_nothing_and_says_info(
        ledger, caplog):  # noqa: F811
    _live_shaped(ledger)                   # the loss is BEFORE the Webull high
    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        pf = rebuild_portfolio(ledger, 1000.0,
                               fills=load_fills(ledger, strict=True))
    ex = pf.mandate_exclusion
    assert ex.shift_float_equity == 0.0
    assert ex.shift_cash == pytest.approx(65.10)
    assert ex.shift_reserve == pytest.approx(65.10)
    (line,) = _mandate_lines(caplog)
    assert "float equity +$0.00" in line.getMessage()
    assert line.levelno == logging.INFO


# ----------------------------------------------------------------- T-M4
def test_a_webull_fill_that_lost_its_venue_label_was_quietly_excluded(
        ledger, caplog):  # noqa: F811
    """CM3. Live: refused loudly and typed so the engine routes it. Replay: named."""
    # --- live
    pf = Portfolio(starting_cash=1000.0, real_desk=True)
    mislabelled = _webull_fill(venue="simulator")
    with pytest.raises(VenueMismatch) as caught:
        pf.apply_fill(mislabelled, fill_key="k1")
    message = str(caught.value)
    assert "simulator" in message
    assert "ledger" in message and "real venue" in message
    assert "held at" not in message, "a flat book was described as holding a position"
    assert "not written" in message, (
        "the refusal must say the row is not written to the ledger")
    # Nothing was booked and the key is not retained, so a repaired retry books.
    assert pf.cash == 1000.0 and not pf.positions
    assert pf.has_fill("k1") is False
    assert pf.apply_fill(_webull_fill(venue="webull"), fill_key="k1") is True

    # apply_order refuses the whole order: all of them, or none of them.
    pf2 = Portfolio(starting_cash=1000.0, real_desk=True)
    good, bad = _webull_fill(occ=OCC), _webull_fill(occ=OCC_A, venue="simulator")
    order = PlacedOrder(
        order_id="o", idempotency_key="k", status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
                           limit_price=1.0, submitted_at=TRADING_TS,
                           profit_target=1000.0),
        submitted_at=TRADING_TS, fills=[good, bad], venue="webull")
    with pytest.raises(VenueMismatch):
        pf2.apply_order(order)
    assert not pf2.positions and pf2.cash == 1000.0, "half an order was booked"

    # --- replay: a pre-existing row with the wrong label is excluded and NAMED
    _fill(ledger, occ=OCC, key="lost-in", qty=1, price=1.0, at=_at(15, 14),
          venue="simulator")            # a Webull buy that lost its stamp
    _fill(ledger, occ=OCC, key="real-out", qty=-1, price=2.0, at=_at(15, 15),
          venue="webull")               # its real sell
    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        rebuilt = rebuild_portfolio(ledger, 1000.0,
                                    fills=load_fills(ledger, strict=True))
    (line,) = _mandate_lines(caplog)
    text = line.getMessage()
    assert "1 simulated fill(s) recorded and not counted" in text
    assert "1 counted fill(s) with no counted lot" in text, (
        "the real sell lost its lot to the mislabel and nobody was told")
    assert rebuilt.mandate_exclusion.real_fills_without_counted_lot == 1


def test_a_simulated_fill_on_a_desk_that_is_not_real_is_still_booked():
    """The other direction: only a real desk refuses. Nothing else changed."""
    pf = Portfolio(starting_cash=1000.0)
    assert pf.real_desk is False
    assert pf.apply_fill(_webull_fill(venue="simulator"), fill_key="k") is True
    assert pf.cash == pytest.approx(1000.0 - 100.0 - FEES)


# ----------------------------------------------------------------- T-M5
@pytest.mark.parametrize("label", [VENUE_UNKNOWN, "ibkr", "simulator+webull",
                                   "some-new-venue"])
def test_a_venue_nobody_recognises_was_dropped_from_the_mandate(
        ledger, label):  # noqa: F811
    """CM4: unknown is not simulated. Only proof of a counterparty may exclude."""
    _webull_trip(ledger, day=15, entry=1.00, exit_=2.00, occ=OCC, key="real")
    _fill(ledger, occ=OCC_A, key="odd-in", qty=1, price=1.0, at=_at(16, 14),
          venue=label)
    _fill(ledger, occ=OCC_A, key="odd-out", qty=-1, price=1.5, at=_at(16, 15),
          venue=label)
    pf = rebuild_portfolio(ledger, 1000.0, fills=load_fills(ledger, strict=True))
    assert pf.real_desk is True
    # 100 + 50 - four fills of FEES: both trips counted.
    assert pf.realised_pnl == pytest.approx(150.0), (
        f"a fill labelled {label!r} was dropped from the mandate")
    assert pf.mandate_exclusion.fills == 0


def test_a_null_venue_row_counts(ledger):  # noqa: F811
    _webull_trip(ledger, day=15, entry=1.00, exit_=2.00, occ=OCC, key="real")
    _fill(ledger, occ=OCC_A, key="null-in", qty=1, price=1.0, at=_at(16, 14))
    ledger.execute("UPDATE fill SET venue = NULL WHERE idempotency_key LIKE 'null-in%'")
    ledger.commit()
    fills = load_fills(ledger, strict=True)
    assert any(f.venue == VENUE_UNKNOWN for _o, _k, f in fills)
    pf = rebuild_portfolio(ledger, 1000.0, fills=fills)
    assert any(p.occ_symbol == OCC_A for p in pf.open_positions), (
        "a row with no recorded venue was dropped from the mandate")


def test_the_simulated_venue_set_is_pinned():
    """Widening it drops real money from the mandate now, so it is pinned."""
    from tbot.broker.base import SIMULATED_VENUES
    assert set(SIMULATED_VENUES) == {"simulator", "sim", "paper_sim", "backtest", "lab"}
    for real in ("webull", "ibkr", VENUE_UNKNOWN, ""):
        assert real not in SIMULATED_VENUES


# ----------------------------------------------------------------- T-M6
def test_book_total_stopped_reconciling_with_the_account(ledger):  # noqa: F811
    """CM8: book_total.net == equity - float, and the simulated tier is listed, not added."""
    _live_shaped(ledger)
    fills = load_fills(ledger, strict=True)
    pf = rebuild_portfolio(ledger, 1000.0, fills=fills)
    trips, orphans = load_round_trips(ledger)
    assert not orphans and len(trips) == 3
    all_time = pnl_summary(trips, now=NOW)["all_time"]

    book = all_time["book_total"]
    assert not pf.open_positions
    assert book["net"] == pytest.approx(round(pf.equity() - 1000.0, 2)), (
        "book_total no longer reconciles with the account to the cent")
    assert book["trades"] == 2 and book["tiers"] == 1
    not_counted = book["not_counted"]
    assert not_counted["trades"] == 1
    assert not_counted["net"] == pytest.approx(-65.10)
    assert not_counted["tiers"] == [SIMULATED]
    assert "not counted" in not_counted["why"]
    # The tier is still listed with its own figures, beside and never added.
    tiers = {t["tier"]: t for t in all_time["tiers"]}
    assert tiers[SIMULATED]["trades"] == 1
    assert book["net"] != pytest.approx(
        round(sum(t.net for t in trips), 2)), "the simulated trip was added back"


def test_a_window_with_no_recorded_tier_reports_unknown_and_counts_nothing_simulated(
        ledger):  # noqa: F811
    """Rewrite of the old `:117-138` test for a real desk (section 2.4).

    Its fixture holds a Webull fill (the `mix-exit` leg), so it is a real desk:
    the book booked nothing here, so `book_total` is a measured zero -- not an
    unknown -- and both trips are listed as not counted.
    """
    _sim_trip(ledger, day=18, entry=1.00, exit_=2.00, key="sim-a", occ=OCC)
    _fill(ledger, occ=SIM_OCC, key="mix", qty=1, price=1.00, at=_at(18, 14, 16),
          venue="simulator")
    _fill(ledger, occ=SIM_OCC, key="mix-exit", qty=-1, price=3.00,
          at=_at(18, 15, 16), venue="webull")
    trips, _ = load_round_trips(ledger)
    all_time = pnl_summary(trips, now=NOW)["all_time"]
    assert all_time["tier"] is None and all_time["net"] is None
    assert sorted(all_time["held_apart"]) == [MIXED, SIMULATED]
    book = all_time["book_total"]
    assert book["trades"] == 0 and book["net"] == 0.0
    assert book["not_counted"]["trades"] == 2
    assert book["not_counted"]["tiers"] == [MIXED, SIMULATED]


def test_a_pure_simulator_twin_keeps_counting_every_trip(ledger):  # noqa: F811
    """CM6's book_total half: no real venue on the ledger, nothing is excluded."""
    _sim_trip(ledger, day=18, entry=1.00, exit_=2.00, key="sim-a", occ=OCC)
    _fill(ledger, occ=SIM_OCC, key="mix", qty=1, price=1.00, at=_at(18, 14, 16),
          venue="simulator")
    _fill(ledger, occ=SIM_OCC, key="mix-exit", qty=-1, price=3.00,
          at=_at(18, 15, 16), venue="sim")
    trips, _ = load_round_trips(ledger)
    book = pnl_summary(trips, now=NOW)["all_time"]["book_total"]
    # Two tiers (simulated, and simulator->sim which is MIXED), both counted:
    # exactly the old test's `trades == 2, tiers == 2`.
    assert book["trades"] == 2 and book["tiers"] == 2
    assert "not_counted" not in book


# ----------------------------------------------------------------- T-M7
def test_the_phantom_sells_stopped_being_called_cross_venue(ledger, caplog):  # noqa: F811
    """CM9: 33-35 are named cross-venue at boot and in the unmatched sells."""
    _sim_trip(ledger, day=14)
    for occ, qty, key in ((OCC_B, 1, "b"), (OCC_A, 2, "a"), (OCC_C, 3, "c")):
        _fill(ledger, occ=occ, key=f"web-{key}-in", qty=qty, price=2.0,
              at=_at(21, 14), venue="webull")
    for occ, qty, key in ((OCC_B, 1, "b"), (OCC_A, 2, "a"), (OCC_C, 3, "c")):
        _fill(ledger, occ=occ, key=f"sim-{key}-out", qty=-qty, price=1.0,
              at=_at(22, 13, 32), venue="simulator")
    for occ, qty, key in ((OCC_B, 1, "b"), (OCC_A, 2, "a"), (OCC_C, 3, "c")):
        _fill(ledger, occ=occ, key=f"web-{key}-out", qty=-qty, price=1.5,
              at=_at(22, 17), venue="webull")

    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        pf = rebuild_portfolio(ledger, 1000.0,
                               fills=load_fills(ledger, strict=True))
    (line,) = _mandate_lines(caplog)
    assert "3 cross-venue sell(s) already refused" in line.getMessage()
    assert pf.mandate_exclusion.cross_venue_sells == 3
    errors = [r for r in caplog.records
              if r.levelno == logging.ERROR and "cross-venue" in r.getMessage()]
    assert len(errors) == 1 and "3 cross-venue fill(s)" in errors[0].getMessage()

    _trips, orphans = load_round_trips(ledger)
    crossed = [o for o in orphans if o.get("reason") == CROSS_VENUE]
    assert len(crossed) == 6 and all(o["held_at"] == ["webull"] for o in crossed)


# ----------------------------------------------------------------- T-M8
def test_the_lab_lost_its_own_simulated_fills(ledger):  # noqa: F811
    """CM6: a directly constructed Portfolio is not a real desk and books as before."""
    pf = Portfolio(starting_cash=1000.0)
    assert pf.real_desk is False and pf.mandate_exclusion is None
    assert pf.apply_fill(_webull_fill(venue="simulator", qty=1, price=1.0),
                         fill_key="a")
    assert pf.apply_fill(_webull_fill(venue="simulator", qty=-1, price=2.0,
                                      at=_at(15, 15)), fill_key="b")
    assert pf.realised_pnl == pytest.approx(100.0)
    # The two other places that build their own books are RUN, not grepped: a
    # source-text search would pass if either were handed the fact under another
    # name. Each must be a not-real desk and must go on booking a fill labelled
    # with the simulator's own venue.
    from tbot.broker.simulator import SimulatedBroker
    from tbot.research import intraday_exit_replay as replay_mod
    from tbot.shadow_learning.research.lab import BookSpec, LabBook

    simulator = SimulatedBroker().venue
    lab_book = LabBook.build(BookSpec(
        book_id="T_rule_m", name="rule m", dte_min=1, dte_max=45,
        max_cost_per_contract=800.0, max_hold_hours=2.0, target_fraction=0.5,
        hypothesis="a fixture, not a strategy", capital=1000.0))
    replay_book = replay_mod._ReplayBook.opened(
        replay_mod.ReplayConfig.from_live_config(
            {"capital": 1000.0, "max_cost_per_contract": 250.0, "min_premium": 0.5,
             "max_spread_fraction": 0.05, "min_open_interest": 200,
             "max_concurrent_positions": 5, "max_dte": 45, "cycle_seconds": 60,
             "profile": "test"}))
    for name, portfolio in (("lab", lab_book.portfolio),
                            ("intraday replay", replay_book.portfolio)):
        assert portfolio.real_desk is False, f"the {name} book was made a real desk"
        assert portfolio.apply_fill(
            _webull_fill(occ=OCC_C, venue=simulator, price=1.0),
            fill_key=f"{name}-probe") is True, (
            f"the {name} book refused its own simulator's fill")
        assert portfolio.cash == pytest.approx(1000.0 - 100.0 - FEES)
    # Hand-built trips default to "counts".
    trip = RoundTrip(occ_symbol=OCC, quantity=1, entry_price=1.0, exit_price=2.0,
                     entry_fees=0.0, exit_fees=0.0, opened_at=_at(15), closed_at=_at(16),
                     entry_venue="simulator", exit_venue="simulator")
    book = pnl_summary([trip], now=NOW)["all_time"]["book_total"]
    assert book["trades"] == 1 and book["net"] == pytest.approx(100.0)
    assert "not_counted" not in book


def test_a_pure_simulator_store_changed_by_a_byte(ledger, caplog):  # noqa: F811
    _sim_trip(ledger, day=14)
    _sim_trip(ledger, day=15, occ=OCC, key="sim2", entry=1.0, exit_=3.0)
    fills = load_fills(ledger, strict=True)
    with caplog.at_level(logging.DEBUG):
        pf = rebuild_portfolio(ledger, 1000.0, fills=fills)
    assert pf.real_desk is False
    assert pf.mandate_exclusion is None or pf.mandate_exclusion.real_desk is False
    assert not _mandate_lines(caplog), "the mandate line printed on a store with no real venue"
    naive = Portfolio(starting_cash=1000.0)
    for _o, key, fill in fills:
        naive.apply_fill(fill, fill_key=key)
    assert _book(pf) == _book(naive)
    assert pf.realised_pnl == pytest.approx(-65.0 + 200.0)
    trips, _ = load_round_trips(ledger)
    assert all(t.counts_toward_mandate for t in trips)


# ----------------------------------------------------------------- T-M9
_SHAPES = {
    "empty": [],
    "simulator-only": [("simulator", 1.0, 2.0)],
    "unknown-only": [(VENUE_UNKNOWN, 1.0, 2.0)],
    "webull": [("webull", 1.0, 2.0)],
    "mixed": [("simulator", 1.0, 2.0), ("webull", 1.0, 2.0)],
    "combined-label": [("simulator+webull", 1.0, 2.0)],
    "sim-and-unknown": [("simulator", 1.0, 2.0), (VENUE_UNKNOWN, 1.0, 2.0)],
}


@pytest.mark.parametrize("shape", sorted(_SHAPES))
def test_the_two_answers_to_is_this_a_real_desk_disagreed(ledger, shape):  # noqa: F811
    """Three readers, one answer: replay, the round-trip pairing, the desk guard."""
    from tbot.app import ledger_venues
    contracts = [OCC, OCC_A, OCC_B]
    for i, (venue, entry, exit_) in enumerate(_SHAPES[shape]):
        _fill(ledger, occ=contracts[i], key=f"s{i}-in", qty=1, price=entry,
              at=_at(15 + i, 14), venue=venue)
        _fill(ledger, occ=contracts[i], key=f"s{i}-out", qty=-1, price=exit_,
              at=_at(15 + i, 15), venue=venue)
    # A simulator trip is always present as the probe: is it counted or not?
    _sim_trip(ledger, day=14)

    fills = load_fills(ledger, strict=True)
    replay_says = rebuild_portfolio(ledger, 1000.0, fills=fills).real_desk
    guard_says = ledger_venues(ledger, fills=fills) != ()
    trips, _ = read_round_trips(ledger)
    probe = next(t for t in trips if t.occ_symbol == SIM_OCC)
    pairing_says = not probe.counts_toward_mandate

    assert replay_says == guard_says == pairing_says, (
        f"{shape}: replay {replay_says}, guard {guard_says}, pairing {pairing_says}")


def test_the_real_desk_predicates_share_the_apps_semantics():
    from tbot.app import _venues_of
    from tbot.risk.portfolio import real_venues_named
    labels = ["simulator", "webull", None, VENUE_UNKNOWN, "simulator+ibkr", "sim",
              "webull"]
    rows = [("o", "k", Fill(occ_symbol=OCC, quantity=1, price=1.0, fees=0.0,
                            filled_at=_at(15), venue=v)) for v in labels
            if v is not None]
    assert real_venues_named(labels) == _venues_of(rows)


# ----------------------------------------------------------------- T-M10
def _booted_book(data_dir, monkeypatch, env_extra):
    """The book ``app.build`` hands the engine, from the real boot path.

    ``build`` is what reads the environment, opens the ledger, reads it strictly
    and replays it, so a restart that rebuilt a different mandate can only be
    caught by going through it. ``.env`` loading is neutralised (the repo's own
    file is not this test's input) and the venue adapter is stubbed to "not
    available", so nothing here can reach a network or a venue whatever the
    variables say.
    """
    import tbot.app as app_module
    monkeypatch.setattr(app_module, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(app_module, "_live_broker", lambda *a, **k: None)
    for key in ("TBOT_ALLOW_WEBULL", "TBOT_DRY_RUN"):
        monkeypatch.delenv(key, raising=False)
    env = {"TBOT_DATA_DIR": str(data_dir), "TBOT_DRY_RUN": "true", **env_extra}
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    booted = app_module.build(env)
    try:
        pf = booted.engine.portfolio
        ex = pf.mandate_exclusion
        return (_book(pf),
                (ex.real_desk, ex.fills, ex.round_trips, ex.net,
                 ex.cross_venue_sells, ex.real_fills_without_counted_lot,
                 ex.shift_cash, ex.shift_reserve, ex.shift_float_equity),
                pf.real_desk)
    finally:
        booted.close()


def test_a_restart_rebuilt_a_different_mandate(tmp_path, monkeypatch):
    """CM1: armed and unarmed boots of one ledger give one book -- through ``build``.

    On 21 Sep the environment is what failed: an unarmed restart over Webull
    fills booted a different desk from the armed one. Rule M's fact ("this is a
    real desk's ledger") is a property of the rows, so it must not depend on the
    variables ``app.build`` reads. Run through ``build`` itself, with the
    variables actually varying, so a change anywhere between the environment and
    the book -- ``build``, ``rebuild_portfolio`` or the ``Portfolio`` -- is seen.
    """
    from tbot.storage.db import connect, migrate
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    conn = connect(data_dir / "tbot.sqlite3")
    migrate(conn)
    _live_shaped(conn)
    conn.close()

    boots = [_booted_book(data_dir, monkeypatch, extra)
             for extra in ({}, {"TBOT_ALLOW_WEBULL": "1"}, {},
                           {"TBOT_ALLOW_WEBULL": "1"})]
    books = [b[0] for b in boots]
    records = [b[1] for b in boots]
    assert books[0] == books[1] == books[2] == books[3]
    assert records[0] == records[1] == records[2] == records[3]
    assert all(b[2] is True for b in boots), "a boot did not treat this as a real desk"
    cash, reserve, float_equity = books[0][:3]
    assert (cash, reserve, float_equity) == (
        pytest.approx(1119.80), pytest.approx(169.90), pytest.approx(949.90))


def test_the_mandate_boot_line_stopped_naming_what_it_excluded(
        ledger, caplog):  # noqa: F811
    """The section 3.5 format, on the live shape: 5 fills, 3 of them phantom sells."""
    _sim_trip(ledger, day=14)
    _webull_trip(ledger, day=15, entry=1.00, exit_=2.70, occ=OCC, key="w1")
    for occ, qty in ((OCC_B, 1), (OCC_A, 2), (OCC_C, 3)):
        _fill(ledger, occ=occ, key=f"web-{qty}-in", qty=qty, price=1.0,
              at=_at(21, 14), venue="webull")
        _fill(ledger, occ=occ, key=f"sim-{qty}-out", qty=-qty, price=0.5,
              at=_at(22, 13, 32), venue="simulator")
        _fill(ledger, occ=occ, key=f"web-{qty}-out", qty=-qty, price=1.2,
              at=_at(22, 17), venue="webull")
    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        rebuild_portfolio(ledger, 1000.0, fills=load_fills(ledger, strict=True))
    (line,) = _mandate_lines(caplog)
    assert line.getMessage() == (
        "mandate: counting real-venue fills only; 5 simulated fill(s) recorded "
        "and not counted (2 in 1 round trip, net -$65.10; 3 cross-venue sell(s) "
        "already refused; 0 counted fill(s) with no counted lot); vs counting "
        "them: cash +$65.10, reserve +$65.10, float equity +$0.00")
    assert line.levelno == logging.INFO


# ----------------------------------------------------------------- T-M11
def test_a_mixed_venue_round_trip_broke_book_totals_reconciliation(
        ledger, caplog):  # noqa: F811
    """CM5: opened at the simulator, closed at Webull. Neither leg is counted."""
    _webull_trip(ledger, day=15, entry=1.00, exit_=2.70, occ=OCC, key="w1")
    _fill(ledger, occ=SIM_OCC, key="x-in", qty=1, price=1.0, at=_at(16, 14),
          venue="simulator")
    _fill(ledger, occ=SIM_OCC, key="x-out", qty=-1, price=3.0, at=_at(16, 15),
          venue="webull")

    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        pf = rebuild_portfolio(ledger, 1000.0,
                               fills=load_fills(ledger, strict=True))
    trips, _orphans = load_round_trips(ledger)
    all_time = pnl_summary(trips, now=NOW)["all_time"]
    book = all_time["book_total"]

    assert not pf.open_positions
    assert book["net"] == pytest.approx(round(pf.equity() - 1000.0, 2)), (
        "book_total and the account disagree over a straddling trip")
    assert book["trades"] == 1
    assert book["not_counted"]["trades"] == 1
    assert book["not_counted"]["tiers"] == [MIXED]
    straddle = next(t for t in trips if t.occ_symbol == SIM_OCC)
    assert straddle.counts_toward_mandate is False
    assert straddle.as_row()["why_held_apart"] == (
        "opened at simulator and not counted, closed at webull; the mandate "
        "book booked neither leg; reconcile by hand")
    (line,) = _mandate_lines(caplog)
    assert "1 counted fill(s) with no counted lot" in line.getMessage()
    assert pf.mandate_exclusion.real_fills_without_counted_lot == 1
    # The sell was refused by the book, not booked as an uncovered short.
    assert all(p.quantity >= 0 for p in pf.positions.values())


# ----------------------------------------------------------------- T-M12
def test_the_first_webull_fill_quietly_orphaned_the_simulated_history(
        ledger, caplog):  # noqa: F811
    """CM7: a store with no real venue at boot records its FIRST Webull fill."""
    pf = Portfolio(starting_cash=1000.0)
    pf.apply_fill(_webull_fill(venue="simulator", qty=1, price=1.22),
                  fill_key="s1")
    pf.apply_fill(_webull_fill(venue="simulator", qty=-1, price=0.57,
                               at=_at(15, 15)), fill_key="s2")
    with caplog.at_level(logging.ERROR, logger="tbot.risk.portfolio"):
        pf.apply_fill(_webull_fill(occ=OCC_A, venue="webull", at=_at(16)),
                      fill_key="w1")
        pf.apply_fill(_webull_fill(occ=OCC_B, venue="webull", at=_at(16, 15)),
                      fill_key="w2")
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1, "one ERROR at the first real-venue fill, not one per fill"
    text = errors[0].getMessage()
    assert "-$65.10" in text and "next restart" in text
    assert pf.real_desk is False, "the live book must not change its own rules"

    # A rebuild of the resulting ledger excludes them and reports the shift.
    _fill(ledger, occ=SIM_OCC, key="s1", qty=1, price=1.22, at=_at(15, 14),
          venue="simulator")
    _fill(ledger, occ=SIM_OCC, key="s2", qty=-1, price=0.57, at=_at(15, 15),
          venue="simulator")
    _fill(ledger, occ=OCC_A, key="w1", qty=1, price=1.0, at=_at(16),
          venue="webull")
    caplog.clear()
    with caplog.at_level(logging.INFO):
        rebuilt = rebuild_portfolio(ledger, 1000.0,
                                    fills=load_fills(ledger, strict=True))
    assert not [r for r in caplog.records
                if "first real-venue fill" in r.getMessage()], (
        "the boot replay cried the mid-process transition on every restart")
    assert rebuilt.real_desk is True
    assert rebuilt.mandate_exclusion.fills == 2
    assert rebuilt.mandate_exclusion.shift_cash == pytest.approx(65.10)


# ----------------------------------------------------------------- T-M13
def test_excluding_the_simulated_trip_cleared_a_halt_nobody_acknowledged(
        ledger, tmp_path):  # noqa: F811
    """CM10: Rule M never clears a latch, though it raises float equity above it."""
    from tbot.risk.drawdown import FILENAME as DD_FILE
    from tbot.risk.drawdown import DrawdownHalt, float_state
    from tbot.risk.losing_streak import FILENAME as STREAK_FILE
    from tbot.risk.losing_streak import ConsecutiveLossHalt, losing_streak

    # Two simulated days that each lose more than 10% of the float, and a
    # cumulative drawdown past the 50% halt: the whole-book rule is breached.
    for day, key in ((14, "a"), (15, "b")):
        _fill(ledger, occ=SIM_OCC, key=f"big-{key}-in", qty=1, price=3.00,
              at=_at(day, 13, 47), venue="simulator")
        _fill(ledger, occ=SIM_OCC, key=f"big-{key}-out", qty=-1, price=0.01,
              at=_at(day, 13, 52), venue="simulator")
    # The Webull trip comes FIRST: a winner as the newest traded day would
    # break the whole-book streak, and the point is that the whole-book rule
    # is breached and the counted book is not.
    _fill(ledger, occ=OCC, key="w-in", qty=1, price=1.0, at=_at(13, 14),
          venue="webull")
    _fill(ledger, occ=OCC, key="w-out", qty=-1, price=1.1, at=_at(13, 15),
          venue="webull")
    config = {"capital": 1000.0, "drawdown_halt_fraction": 0.5,
              "consecutive_loss_days": 2, "consecutive_loss_day_fraction": 0.10}
    fills = load_fills(ledger, strict=True)

    whole = Portfolio(starting_cash=1000.0)
    for _o, key, fill in fills:
        whole.apply_fill(fill, fill_key=key)
    assert float_state(whole, config).breached and losing_streak(whole, config).breached

    data_dir = tmp_path / "data"
    dd = DrawdownHalt(data_dir / DD_FILE)
    st = ConsecutiveLossHalt(data_dir / STREAK_FILE)
    now = dt.datetime(2026, 9, 17, 14, tzinfo=dt.UTC)
    assert dd.arm(float_state(whole, config), now)
    assert st.arm(losing_streak(whole, config), now)
    before = {p.name: p.read_bytes() for p in data_dir.iterdir()}
    assert set(before) == {DD_FILE, STREAK_FILE}

    counted = rebuild_portfolio(ledger, 1000.0, fills=fills)
    # Exclusion really did lift float equity out of the halt.
    assert not float_state(counted, config).breached
    assert not losing_streak(counted, config).breached

    # The real consumer. `Engine._drawdown_gate` and `_consecutive_loss_gate`
    # are what read the counted book every cycle, decide "breached or not" and
    # either arm, expire an acknowledgement or leave the latch alone. Nothing in
    # `rebuild_portfolio` can reach a latch file, so the question is whether the
    # gate lifts a halt it armed because the book has since risen above the
    # level. It must not: only the operator's clear command does.
    from tbot.config import load_config
    from tests.test_halts_book_exits import engine_for, snapshot_of
    full = {**load_config(env={}), **config}
    eng = engine_for(counted, snapshot_of(), now=now, config=full,
                     drawdown_halt=DrawdownHalt(data_dir / DD_FILE),
                     consecutive_loss_halt=ConsecutiveLossHalt(data_dir / STREAK_FILE))
    drawdown_says = eng._drawdown_gate({})
    streak_says = eng._consecutive_loss_gate()
    assert drawdown_says and drawdown_says.startswith("DRAWDOWN HALT"), (
        f"the engine lifted a drawdown halt nobody acknowledged: {drawdown_says!r}")
    assert streak_says and streak_says.startswith("LOSING STREAK HALT"), (
        f"the engine lifted a losing-streak halt nobody acknowledged: {streak_says!r}")

    after = {p.name: p.read_bytes() for p in data_dir.iterdir()}
    assert after == before, "rebuilding the book or gating on it touched a latch file"
    dd3 = DrawdownHalt(data_dir / DD_FILE)
    st3 = ConsecutiveLossHalt(data_dir / STREAK_FILE)
    assert dd3.record().halted and st3.record().halted
    assert dd3.expire_acknowledgement(float_state(counted, config)) is False
    assert dd3.record().halted and st3.record().halted
    assert {p.name: p.read_bytes() for p in data_dir.iterdir()} == before


# ----------------------------------------------------------------- T-M14
def test_a_flat_book_forgot_it_was_a_real_desk(ledger):  # noqa: F811
    """CM11: a real desk that goes flat still refuses a simulated fill."""
    _webull_trip(ledger, day=15, entry=1.00, exit_=2.00, occ=OCC, key="w1")
    pf = rebuild_portfolio(ledger, 1000.0, fills=load_fills(ledger, strict=True))
    assert not pf.open_positions, "the fixture must end flat"
    assert pf.real_desk is True
    with pytest.raises(VenueMismatch):
        pf.apply_fill(_webull_fill(occ=OCC_A, venue="simulator", at=_at(18)),
                      fill_key="late")
    assert not any(p.occ_symbol == OCC_A for p in pf.positions.values())
    # ... and stays one after trading and going flat live.
    assert pf.apply_fill(_webull_fill(occ=OCC_A, venue="webull", at=_at(18)),
                         fill_key="w-live-in")
    assert pf.apply_fill(_webull_fill(occ=OCC_A, qty=-1, price=2.0,
                                      venue="webull", at=_at(18, 15)),
                         fill_key="w-live-out")
    with pytest.raises(VenueMismatch):
        pf.apply_fill(_webull_fill(occ=OCC_B, venue="sim", at=_at(19)),
                      fill_key="late2")


# ----------------------------------------------------------------- T-M15
def test_the_simulated_venue_list_was_spelled_out_twice_again():
    """CM12: one object, defined in broker/base.py, re-exported by identity."""
    from tbot.app import SIMULATED_VENUES as FROM_APP
    from tbot.broker import base
    from tbot.learning.calibration import SIMULATED_VENUES as FROM_CAL
    from tbot.research.option_book_replay import SIMULATED_VENUES as FROM_REPLAY
    from tbot.storage import roundtrips
    from tbot.storage.ledger_join import SIMULATED_VENUES as FROM_JOIN
    from tbot.web.api import SIMULATED_VENUES as FROM_API

    canonical = base.SIMULATED_VENUES
    assert roundtrips.SIMULATED_VENUES is canonical
    for name, obj in (("app", FROM_APP), ("calibration", FROM_CAL),
                      ("option_book_replay", FROM_REPLAY),
                      ("ledger_join", FROM_JOIN), ("web.api", FROM_API)):
        assert obj is canonical, f"{name} holds its own copy of SIMULATED_VENUES"

    offenders = set()
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            literal = None
            if isinstance(node, ast.Set):
                literal = node
            elif (isinstance(node, ast.Call) and getattr(node.func, "id", "")
                    == "frozenset" and node.args
                    and isinstance(node.args[0], (ast.Set, ast.List, ast.Tuple))):
                literal = node.args[0]
            if literal is None:
                continue
            strings = {e.value for e in literal.elts
                       if isinstance(e, ast.Constant) and isinstance(e.value, str)}
            if "simulator" in strings and len(strings) > 1:
                offenders.add(str(path.relative_to(SRC)))
    assert offenders == {"broker/base.py"}, (
        f"exactly one place may spell the list out, found: {sorted(offenders)}")


# ----------------------------------------------------------------- T-M16
def test_a_simulated_sell_was_blamed_for_a_real_fill_with_no_lot(
        ledger, caplog):  # noqa: F811
    """Only an excluded BUY can be why a counted sell found no lot.

    The boot line says "N counted fill(s) with no counted lot" so an operator
    told to reconcile by hand knows a simulated buy took the lot away. That
    claim needs an excluded buy. A simulated SELL on the contract opens no lot
    and removes none, so a real sell that finds nothing to close on the same
    contract has some other cause (an unreconciled position, a lost row), and
    blaming the exclusion would send the operator looking in the wrong place.
    """
    _webull_trip(ledger, day=15, entry=1.00, exit_=2.00, occ=OCC, key="w1")
    _fill(ledger, occ=OCC_A, key="sim-orphan-out", qty=-1, price=1.0,
          at=_at(16, 13), venue="simulator")           # a simulated SELL only
    _fill(ledger, occ=OCC_A, key="real-orphan-out", qty=-1, price=1.5,
          at=_at(16, 15), venue="webull")               # a real sell, no lot

    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        pf = rebuild_portfolio(ledger, 1000.0,
                               fills=load_fills(ledger, strict=True))
    assert pf.mandate_exclusion.fills == 1
    assert pf.mandate_exclusion.real_fills_without_counted_lot == 0, (
        "a simulated sell was named as the reason a real sell had no lot")
    assert "0 counted fill(s) with no counted lot" in (
        _mandate_lines(caplog)[0].getMessage())


# ----------------------------------------------------------------- T-M17
@pytest.mark.parametrize(("amount", "text"), [
    (65.08, "+$65.08"),
    (-65.08, "-$65.08"),
    (65.079, "+$65.08"),      # rounded to the cent, not truncated
    (-65.076, "-$65.08"),
    (0.0, "+$0.00"),
    (-0.0, "+$0.00"),
    (0.004, "+$0.00"),
    (-0.004, "+$0.00"),       # float noise around zero is zero, never "-$0.00"
    (-1e-12, "+$0.00"),
    (1234.5, "+$1234.50"),
])
def test_a_dollar_amount_near_zero_was_printed_with_a_minus_sign(amount, text):
    """The mandate line picks INFO or WARNING on the exact zero this prints."""
    from tbot.risk.portfolio import signed_usd
    assert signed_usd(amount) == text
