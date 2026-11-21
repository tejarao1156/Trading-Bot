"""N16 slice 2a (20 Nov 2026): a stale ``pending`` Sell request can no longer sell a later re-buy.

``manual_close_request.status`` has allowed ``expired`` since the table was made (9 Nov) and nothing
wrote it. A request is resolved ``applied`` when its lot leaves the book in a cycle's own diff or in a
lane pass. When that resolution is lost (a restart between the close and the resolve, an error in the
resolve, a write that failed) the row stays ``pending`` for a lot that is gone. The pickup hands the
engine every pending symbol, so the day the same contract is bought again the engine sells the NEW lot,
now within about a second (the fast lane): a Sell the operator asked for on a lot that no longer
existed (the instant-sell brief, section 3.6; known limit E13 of the Sell entry).

Two rules, both in ``Application._apply_manual_close_requests`` (every pickup: the cycle's, the engine's
T0 re-read and the lane's two), and both leave the row ``expired``, never silently pending:

1. the lot is not held, and the request is older than ``MANUAL_CLOSE_STALE_AFTER_S``;
2. the lot is held, but it was opened more than ``MANUAL_CLOSE_REBUY_MARGIN_S`` after the request was
   written, so the request cannot be for it.

``expired`` carries no price and no fill (unknown is not zero): a lot that WAS sold for the request has its
sale in the ledger's fills, and the request was simply never resolved.
"""
from __future__ import annotations

import datetime as dt
import logging

import pytest

import tbot.app as app_module
from tbot.app import (
    MANUAL_CLOSE_REBUY_MARGIN_S,
    MANUAL_CLOSE_STALE_AFTER_S,
)
from tbot.broker.base import Fill
from tbot.storage.manual_close import (
    insert_request,
    load_requests,
    mark_applied,
    mark_expired,
    pending_by_symbol,
)
from tests.test_sell_lane_loop import OCC, WALL0, Rig


@pytest.fixture(autouse=True)
def _no_signal_handlers(monkeypatch):
    monkeypatch.setattr(app_module.signal, "signal", lambda *a, **k: None)


@pytest.fixture()
def rig(tmp_path, monkeypatch):
    """The lane tests' own fixture (``tests/test_sell_lane_loop.py``), built from its ``Rig``."""
    made: list[Rig] = []

    def make(**kw) -> Rig:
        r = Rig(tmp_path, monkeypatch, **kw)
        made.append(r)
        return r

    yield make
    for r in made:
        r.conn.close()
        assert r.engine.now_errors == [], r.engine.now_errors


@pytest.fixture()
def lines():
    """Every message the application's own logger writes (``build`` can drop a caplog handler)."""
    seen: list[str] = []

    class _Keep(logging.Handler):
        def emit(self, record):
            seen.append(record.getMessage())

    handler = _Keep(level=logging.DEBUG)
    old = app_module.log.level
    app_module.log.addHandler(handler)
    app_module.log.setLevel(logging.DEBUG)
    yield seen
    app_module.log.removeHandler(handler)
    app_module.log.setLevel(old)

LATER = WALL0 + dt.timedelta(seconds=MANUAL_CLOSE_STALE_AFTER_S + 60.0)


def _status(r: Rig) -> list[str]:
    return [q.status for q in load_requests(r.conn)]


def _sell(r: Rig, at: dt.datetime, *, key: str = "sell-1") -> None:
    """The lot leaves the book at ``at`` (a stop, the cycle's ladder, anything that is not the lane)."""
    pos = next(p for p in r.engine.portfolio.open_positions if p.occ_symbol == OCC)
    r.engine.portfolio.apply_fill(
        Fill(occ_symbol=OCC, quantity=-pos.quantity, price=1.4, fees=0.1, filled_at=at,
             spread_at_fill=0.1, venue="webull"), fill_key=key)


def _buy(r: Rig, at: dt.datetime, *, key: str = "buy-2") -> None:
    r.engine.portfolio.apply_fill(
        Fill(occ_symbol=OCC, quantity=1, price=2.0, fees=0.1, filled_at=at, spread_at_fill=0.1,
             venue="webull"), fill_key=key)


def _click(r: Rig, at: dt.datetime) -> int:
    request = insert_request(r.conn, occ_symbol=OCC, requested_at=at, source="dashboard")
    r.conn.commit()
    return request.id


# ------------------------------------------------------------------ the storage function
def test_mark_expired_resolves_only_a_pending_row(rig):
    r = rig()
    rid = _click(r, WALL0)
    assert mark_expired(r.conn, request_id=rid, expired_at=LATER) is True
    row = load_requests(r.conn)[0]
    assert (row.status, row.applied_price, row.fill_id) == ("expired", None, None)
    assert row.applied_at == LATER.astimezone(dt.UTC).isoformat()
    assert mark_expired(r.conn, request_id=rid, expired_at=LATER) is False, "an expired row was expired twice"
    assert pending_by_symbol(r.conn) == {}


def test_mark_expired_never_flips_a_resolved_row(rig):
    r = rig()
    rid = _click(r, WALL0)
    assert mark_applied(r.conn, request_id=rid, applied_at=LATER, applied_price=1.5, fill_id="f1")
    assert mark_expired(r.conn, request_id=rid, expired_at=LATER) is False
    assert _status(r) == ["applied"]


def test_mark_expired_refuses_a_naive_time(rig):
    r = rig()
    rid = _click(r, WALL0)
    with pytest.raises(ValueError):
        mark_expired(r.conn, request_id=rid, expired_at=dt.datetime(2026, 11, 20, 15, 0))
    assert _status(r) == ["pending"]


def test_an_expired_row_leaves_the_contract_free_to_be_asked_again(rig):
    """The schema's own promise: a resolved row leaves no row at its key."""
    r = rig()
    rid = _click(r, WALL0)
    mark_expired(r.conn, request_id=rid, expired_at=LATER)
    _click(r, LATER)
    assert sorted(_status(r)) == ["expired", "pending"]


# ----------------------------------------------------------------------- rule 1: the lot is gone
def test_a_request_for_a_lot_already_gone_sold_the_next_one_bought(rig):
    """The mistake, end to end. A request is pending; its lot leaves the book and the resolution is
    lost; hours later the contract is bought again. The pickup used to hand the engine the stale
    request and the new lot was sold. It is now expired at the first pickup after the lot is gone, and
    again nothing reaches the engine when the re-buy comes first."""
    r = rig()
    _click(r, WALL0 + dt.timedelta(seconds=5))
    _sell(r, WALL0 + dt.timedelta(seconds=30))

    r.app._apply_manual_close_requests(LATER)           # the first pickup after the lot is gone
    assert _status(r) == ["expired"]
    assert r.engine.manual_close_requested == frozenset()

    _buy(r, LATER + dt.timedelta(hours=1))               # the contract is bought again
    r.app._apply_manual_close_requests(LATER + dt.timedelta(hours=1, minutes=1))
    assert r.engine.manual_close_requested == frozenset(), "the stale request reached the new lot"
    assert _status(r) == ["expired"]


def test_a_stale_request_was_handed_to_the_engine_with_the_lot_re_bought_before_any_pickup(rig):
    """Rule 2: the re-buy comes before any pickup saw the gone lot (a restart in between lost the
    carry). The lot held now was opened an hour after the request: the request is not for it."""
    r = rig()
    _click(r, WALL0 + dt.timedelta(seconds=5))
    _sell(r, WALL0 + dt.timedelta(seconds=30))
    _buy(r, WALL0 + dt.timedelta(hours=1))
    r.app._apply_manual_close_requests(WALL0 + dt.timedelta(hours=1, seconds=30))
    assert r.engine.manual_close_requested == frozenset(), "the stale request sold the new lot"
    assert _status(r) == ["expired"]


def test_a_request_for_a_lot_still_held_is_still_picked_up(rig):
    """The control: the lot is held and was opened before the click. Nothing is expired, however old
    the request, and the engine is handed the symbol."""
    r = rig()
    _click(r, WALL0 + dt.timedelta(seconds=5))
    r.app._apply_manual_close_requests(LATER)
    assert _status(r) == ["pending"]
    assert r.engine.manual_close_requested == frozenset({OCC})


def test_a_young_request_for_a_lot_that_is_not_held_is_left_alone(rig):
    """A request younger than the stale age is not expired: the click and the pickup may race, and
    the row is resolved by the cycle's own diff when its lot leaves the book in this cycle."""
    r = rig()
    _click(r, WALL0 + dt.timedelta(seconds=5))
    _sell(r, WALL0 + dt.timedelta(seconds=30))
    r.app._apply_manual_close_requests(
        WALL0 + dt.timedelta(seconds=5 + MANUAL_CLOSE_STALE_AFTER_S - 1.0))
    assert _status(r) == ["pending"]
    r.app._apply_manual_close_requests(
        WALL0 + dt.timedelta(seconds=5 + MANUAL_CLOSE_STALE_AFTER_S + 1.0))
    assert _status(r) == ["expired"]


def test_a_request_the_lane_has_not_resolved_yet_is_not_expired(rig):
    """The lane's carry (F-L1b): a lane close whose resolution the lock bound cut is resolved by the
    next cycle's top, with its real price; the cleanup must not take it first."""
    r = rig()
    _click(r, WALL0 + dt.timedelta(seconds=5))
    _sell(r, WALL0 + dt.timedelta(seconds=30))
    r.app._lane_unresolved = {OCC}
    r.app._apply_manual_close_requests(LATER)
    assert _status(r) == ["pending"]


# ------------------------------------------------------------- rule 2: the lot is a newer one
def test_the_rebuy_margin_is_a_margin_not_a_zero(rig):
    """A lot opened a few seconds after the click (a venue stamp ahead of this host's clock, a click
    that landed in the same second as the fill) is still the lot the operator saw."""
    r = rig(held=())
    click_at = WALL0 + dt.timedelta(seconds=100)
    _buy(r, click_at + dt.timedelta(seconds=MANUAL_CLOSE_REBUY_MARGIN_S - 1.0), key="buy-near")
    _click(r, click_at)
    r.app._apply_manual_close_requests(click_at + dt.timedelta(seconds=30))
    assert _status(r) == ["pending"]
    assert r.engine.manual_close_requested == frozenset({OCC})


def test_a_lot_opened_well_after_the_click_is_not_the_requests(rig):
    r = rig(held=())
    click_at = WALL0 + dt.timedelta(seconds=100)
    _buy(r, click_at + dt.timedelta(seconds=MANUAL_CLOSE_REBUY_MARGIN_S + 1.0), key="buy-late")
    _click(r, click_at)
    r.app._apply_manual_close_requests(click_at + dt.timedelta(seconds=30))
    assert _status(r) == ["expired"]
    assert r.engine.manual_close_requested == frozenset()


def test_a_lot_with_no_open_time_is_not_judged(rig):
    """Unknown is not stale: a lot whose ``opened_at`` is unknown keeps the old behaviour."""
    import types

    r = rig()
    _click(r, WALL0 + dt.timedelta(seconds=5))
    lot = types.SimpleNamespace(occ_symbol=OCC, quantity=1, venue="webull", opened_at=None)
    r.engine.portfolio = types.SimpleNamespace(open_positions=[lot])
    r.app._apply_manual_close_requests(LATER)
    assert _status(r) == ["pending"]
    assert r.engine.manual_close_requested == frozenset({OCC})


def test_a_request_with_an_unreadable_time_is_left_alone(rig):
    r = rig()
    rid = _click(r, WALL0)
    r.conn.execute("UPDATE manual_close_request SET requested_at = ? WHERE id = ?",
                   ("2026-11-20 not a time", rid))
    r.conn.commit()
    _sell(r, WALL0 + dt.timedelta(seconds=30))
    r.app._apply_manual_close_requests(LATER)
    assert _status(r) == ["pending"], "a row that cannot be dated was resolved on a guess"


# ------------------------------------------------------------------- where the rules run
def test_the_lane_ran_a_pass_for_a_stale_request_on_a_new_lot(rig):
    """The idle gap's poll: the lot held now is a re-buy and the pending row is older. No pass; the
    row is expired by the lane's own pickup. Without the cleanup the poll saw a held lot with a pending
    request and sold within a second."""
    r = rig(held=())
    click_at = WALL0
    _click(r, click_at)
    _buy(r, WALL0 + dt.timedelta(hours=1))
    r.clock.t = 3600.0 + 120.0
    assert r.app._poll_sell_lane("poll") is False
    assert r.engine.passes == [], "the lane sold a lot bought an hour after the click"
    assert _status(r) == ["expired"]


def test_the_cycle_expired_a_stale_request_at_its_pickup(rig):
    r = rig()
    r.quiet_stages()
    _click(r, WALL0 + dt.timedelta(seconds=5))
    _sell(r, WALL0 + dt.timedelta(seconds=30))
    r.app.run_once(LATER)
    assert _status(r) == ["expired"]


def test_the_cleanup_says_what_it_did(rig, lines):
    r = rig()
    _click(r, WALL0 + dt.timedelta(seconds=5))
    _sell(r, WALL0 + dt.timedelta(seconds=30))
    r.app._apply_manual_close_requests(LATER)
    said = [m for m in lines if "expired" in m and OCC in m]
    assert len(said) == 1, lines
    # M6 of the G2 review: the line said "Nothing was sold for it", which is false when the lane sold the
    # lot and only the resolution was lost (a restart, a failed write): the row says expired and the lot was
    # sold. It now says what is known: no resolution was recorded, and where a sale would be.
    assert "nothing was sold" not in said[0].lower(), said[0]
    assert "no resolution was recorded" in said[0] and "ledger's fills" in said[0], said[0]


def test_an_application_built_without_the_carry_field_still_picked_the_request_up(rig, caplog):
    """Many tests (and replays) build an ``Application`` by hand: the cleanup reads the carry set with a
    default, so a missing attribute is not a fault that logs an exception at every pickup."""
    r = rig()
    _click(r, WALL0 + dt.timedelta(seconds=5))
    del r.app._lane_unresolved
    with caplog.at_level(logging.ERROR, logger="tbot"):
        r.app._apply_manual_close_requests(LATER)
    assert r.engine.manual_close_requested == frozenset({OCC})
    assert [m for m in caplog.records if m.levelno >= logging.ERROR] == []


def test_the_cleanup_failing_left_the_old_behaviour(rig, monkeypatch, caplog):
    """A fault in the cleanup must not stop the pickup: the engine is handed what it was handed
    before this change, and the fault is logged."""
    r = rig()
    _click(r, WALL0 + dt.timedelta(seconds=5))

    def boom(*a, **k):
        raise RuntimeError("cleanup fault")

    monkeypatch.setattr(app_module, "mark_manual_close_expired", boom)
    _sell(r, WALL0 + dt.timedelta(seconds=30))
    with caplog.at_level(logging.WARNING, logger="tbot"):
        r.app._apply_manual_close_requests(LATER)
    assert r.engine.manual_close_requested == frozenset({OCC})
    assert _status(r) == ["pending"]


# ------------------------------------------------ M5 of the G2 review: the values are pinned, not derived
def test_the_stale_constants_are_the_values_the_review_accepted():
    """Pinned BY VALUE. The tests above take their boundaries from the constants, so a constant changed to
    0 or to a huge number moved the boundary with it and nothing failed (review mutants M5: 10 to 0 and to
    1000, 300 to 0 and to 1e9 all survived). These two literals, and the boundary tests below that use
    plain seconds, are what hold them."""
    assert app_module.MANUAL_CLOSE_STALE_AFTER_S == 300.0
    assert app_module.MANUAL_CLOSE_REBUY_MARGIN_S == 10.0


def test_a_request_for_a_gone_lot_expires_between_299_and_301_seconds(rig):
    """Rule 1 at its edge, in plain seconds: a request 299 s old is left alone, 301 s old is expired."""
    r = rig()
    _click(r, WALL0 + dt.timedelta(seconds=5))
    _sell(r, WALL0 + dt.timedelta(seconds=30))
    r.app._apply_manual_close_requests(WALL0 + dt.timedelta(seconds=5 + 299))
    assert _status(r) == ["pending"], "expired before 300 s: the age constant is too small"
    r.app._apply_manual_close_requests(WALL0 + dt.timedelta(seconds=5 + 301))
    assert _status(r) == ["expired"], "not expired after 300 s: the age constant is too large"


def test_a_lot_opened_9_seconds_after_the_click_is_the_requests_and_11_seconds_is_not(rig):
    """Rule 2 at its edge, in plain seconds."""
    for later_s, expect in ((9, "pending"), (11, "expired")):
        r = rig(held=())
        click_at = WALL0 + dt.timedelta(seconds=100)
        _buy(r, click_at + dt.timedelta(seconds=later_s), key=f"buy-{later_s}")
        _click(r, click_at)
        r.app._apply_manual_close_requests(click_at + dt.timedelta(seconds=30))
        assert _status(r) == [expect], (later_s, _status(r))


def test_a_lot_with_a_naive_open_time_was_judged_as_utc(rig):
    """A lot whose ``opened_at`` carries no zone belongs to no session: it must not crash the pickup and
    must not expire a valid request (review mutant: a naive stamp judged as UTC survived). The stamp here
    is an hour AFTER the click, so any reading of it as an instant would expire the row."""
    import types

    r = rig()
    _click(r, WALL0 + dt.timedelta(seconds=5))
    naive = (WALL0 + dt.timedelta(hours=1)).replace(tzinfo=None)
    lot = types.SimpleNamespace(occ_symbol=OCC, quantity=1, venue="webull", opened_at=naive)
    r.engine.portfolio = types.SimpleNamespace(open_positions=[lot])
    r.app._apply_manual_close_requests(LATER)
    assert _status(r) == ["pending"]
    assert r.engine.manual_close_requested == frozenset({OCC})


def test_the_cli_list_said_nothing_was_sold_for_an_expired_request(rig):
    """The same sentence in ``python -m tbot.ops.manual_close --list``: an ``expired`` row can hide a sale
    whose resolution was lost, so the list must not claim there was none."""
    from tbot.ops.manual_close import _list

    r = rig()
    rid = _click(r, WALL0)
    mark_expired(r.conn, request_id=rid, expired_at=LATER)
    out: list[str] = []
    _list(r.conn, out.append)
    text = " ".join(out)
    assert "expired" in text and OCC in text
    assert "nothing was sold" not in text.lower(), text
    assert "no resolution was recorded" in text and "ledger's fills" in text, text


def test_a_failing_expiry_logged_a_traceback_every_poll(rig, monkeypatch, caplog):
    """The lane polls once a second while a request for a held lot is a candidate, and every poll runs the
    pickup and its cleanup. A write that keeps failing logged an ERROR with a traceback each time (the
    56,669-warnings pattern). One traceback per ``LANE_WARN_EVERY_S`` (60 s), the rest at DEBUG; a new
    traceback after the minute."""
    r = rig(held=())
    click_at = WALL0
    _click(r, click_at)
    _buy(r, WALL0 + dt.timedelta(hours=1))            # a request for an older lot: rule 2 applies

    def boom(*a, **k):
        raise RuntimeError("the ledger write failed")

    monkeypatch.setattr(app_module, "mark_manual_close_expired", boom)
    at = WALL0 + dt.timedelta(hours=1, minutes=1)

    def tracebacks() -> int:
        return len([x for x in caplog.records if x.levelno >= logging.ERROR and x.exc_info
                    and "could not be expired" in x.getMessage()])

    with caplog.at_level(logging.DEBUG, logger="tbot"):
        for _ in range(6):
            r.app._apply_manual_close_requests(at, quiet=True)
            r.clock.t += 1.0
        assert tracebacks() == 1, tracebacks()
        r.clock.t += 61.0
        r.app._apply_manual_close_requests(at, quiet=True)
        assert tracebacks() == 2, tracebacks()
    assert _status(r) == ["pending"], "a failed expiry changed the row"
