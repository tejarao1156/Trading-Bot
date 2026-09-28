"""webull-2#8: the protective client_order_id was reused across sessions.

``docs/audit/OPEN-2026-09-27.json`` survivors[9] (``orig_id`` "webull-2#8"):
``base.protective_client_order_id`` digests only ``(venue, occ_symbol,
opened_at, gen)``. The standing sell it names is DAY, so it expires at the
close, and neither caller in this codebase ever advances ``gen`` between
sessions -- ``engine.py``'s one call site (:3467) always passes the default,
0. So a re-protect on the next session, or right after a release, recomputes
the *identical* 32 characters and asks the venue to accept a
``client_order_id`` it may already hold, EXPIRED or CANCELLED, from the
session before. Whether Webull actually refuses that reuse has never been
observed (the finding's own triage note).

Closed here behind ``WEBULL_SESSION_SCOPED_PROTECTIVE_COID_KEY``
(``session_scoped_protective_coid``, off by default): armed,
``WebullBroker._protective_coid`` folds ``market_date(self.now())`` into the
id, computed entirely inside this file so that
``base.protective_client_order_id`` -- depended on verbatim, byte for byte,
by ``tests/test_protection_identity.py`` and several other suites outside
this file's ownership -- is untouched.

Nothing here places a real order: the venue is a scripted fake.
"""
import datetime as dt

import pytest

from tbot.broker.base import protective_client_order_id
from tbot.broker.webull import VENUE, WebullBroker
from tbot.market_calendar import ET

OCC = "TSLA260918C00380000"
OPENED_AT = dt.datetime(2026, 9, 2, 10, 15, tzinfo=ET)

# Two distinct Eastern trading sessions, both well inside market hours, so
# only the calendar date -- never the close -- decides which session a call
# falls in.
SESSION_1_NOW = dt.datetime(2026, 9, 2, 15, 45, tzinfo=ET)  # the day it opened
SESSION_2_NOW = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)   # the next session
SESSION_1_MORNING = dt.datetime(2026, 9, 2, 10, 30, tzinfo=ET)
SESSION_1_AFTERNOON = dt.datetime(2026, 9, 2, 15, 55, tzinfo=ET)

# 2 September 2026 is a normal full session, closing at 16:00 ET. These probe
# the close, not the calendar date: still hours before midnight, so
# `market_date` alone cannot tell them apart from `SESSION_1_MORNING`.
SESSION_1_POST_CLOSE = dt.datetime(2026, 9, 2, 16, 5, tzinfo=ET)   # 5 minutes after the close
SESSION_1_LATE_EVENING = dt.datetime(2026, 9, 2, 22, 0, tzinfo=ET)  # same calendar day, long after

# 4 September 2026 is a Friday; 5-6 September is a weekend; 7 September is
# Labor Day (a holiday, session_for returns None); 8 September (Tuesday) is
# the next real session. Guards the roll-forward itself against landing on a
# date the market never opens.
FRIDAY_POST_CLOSE = dt.datetime(2026, 9, 4, 20, 0, tzinfo=ET)
SATURDAY = dt.datetime(2026, 9, 5, 12, 0, tzinfo=ET)
LABOR_DAY = dt.datetime(2026, 9, 7, 12, 0, tzinfo=ET)
TUESDAY_MORNING = dt.datetime(2026, 9, 8, 10, 0, tzinfo=ET)

CREDS = dict(app_key="k", app_secret="s", account_id="ACC",
             endpoint="api.sandbox.webull.com")


class Resp:
    def __init__(self, body, status_code: int = 200):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


def placed_row(coid: str, *, status: str = "SUBMITTED") -> dict:
    return {"orders": [{"order_status": status, "order_id": "WB-1",
                        "client_order_id": coid}]}


class FakeVenue:
    """Records every order sent and answers from a script. Places nothing
    real -- ``place_order`` only ever returns a scripted, local ``Resp``."""

    def __init__(self, *, open_orders=None, history=None):
        self._open = open_orders if open_orders is not None else Resp({"data": []})
        self._history = history if history is not None else Resp({"data": []})
        self.placed: list[dict] = []

    def place_order(self, account_id, new_orders, client_combo_order_id=None):
        payload = new_orders[0]
        self.placed.append(payload)
        return Resp(placed_row(payload["client_order_id"]))

    def get_order_detail(self, account_id, client_order_id):
        raise AssertionError("this scenario never asks for order detail")

    def cancel_order(self, account_id, client_order_id):
        return Resp({"data": "ok"})

    def list_order_open(self, account_id, pagination_key=None):
        return self._open

    def list_order_history(self, account_id, **kw):
        return self._history


def broker(venue: FakeVenue, *, clock, **kw) -> WebullBroker:
    ticks = iter(range(10_000))
    base = dict(orders=venue, clock=clock,
                monotonic=lambda: float(next(ticks)), sleep=lambda _s: None,
                protective_orders_enabled=True)
    base.update(kw)
    return WebullBroker(**CREDS, **base)


# ------------------------------------------------------------------ the fix, armed
def test_a_protective_coid_was_reused_across_sessions():
    """Armed: the same position's protective id must differ between two
    sessions, or a re-protect the next day reuses the id an earlier, now-dead
    DAY order was placed under.

    Reinstating the defect (making ``_protective_coid`` ignore the switch and
    always return the un-sessioned id) makes this fail: both sides of the
    assertion would be equal.
    """
    day1 = broker(FakeVenue(), clock=lambda: SESSION_1_NOW,
                 session_scoped_protective_coid=True)
    day2 = broker(FakeVenue(), clock=lambda: SESSION_2_NOW,
                 session_scoped_protective_coid=True)

    coid_day1 = day1._protective_coid(OCC, OPENED_AT)
    coid_day2 = day2._protective_coid(OCC, OPENED_AT)

    assert coid_day1 != coid_day2, (
        f"the protective coid ({coid_day1}) was reused across sessions even "
        f"with the fix armed")


def test_a_restart_within_the_same_session_recomputed_the_identical_coid():
    """Armed: a restart mid-session must still find its own resting order --
    the session component may not vary within one Eastern calendar day."""
    morning = broker(FakeVenue(), clock=lambda: SESSION_1_MORNING,
                     session_scoped_protective_coid=True)
    afternoon = broker(FakeVenue(), clock=lambda: SESSION_1_AFTERNOON,
                       session_scoped_protective_coid=True)

    assert (morning._protective_coid(OCC, OPENED_AT)
            == afternoon._protective_coid(OCC, OPENED_AT)), (
        "a restart within the same session must recompute the same 32 "
        "characters, or it can never find the order it already placed")


def test_protection_state_read_back_the_same_id_protect_placed_under():
    """Armed: reading back ``protection_state`` for the same
    ``(occ, opened_at, gen)`` within the same session must ask about the
    exact id ``protect`` would place under -- otherwise a ratchet or a
    release can never find the order it is supposed to amend or cancel."""
    b = broker(FakeVenue(), clock=lambda: SESSION_1_NOW,
              session_scoped_protective_coid=True)

    expected = b._protective_coid(OCC, OPENED_AT, gen=0)
    reading = b.protection_state(OCC, OPENED_AT, open_rows=[])

    assert reading.client_order_id == expected


def test_a_same_day_post_close_reprotect_reused_the_id_the_close_had_just_expired():
    """Armed: a re-protect minutes after THIS SAME DAY's close -- the very
    first cycle after the DAY order that held this exact id just expired at
    16:00 ET -- must not recompute that id. A session key folded only from
    ``market_date`` (the Eastern calendar date) does not change until
    midnight, so it cannot tell 15:55 ET (order still resting) from 16:05 ET
    (order just expired) apart, reproducing the exact reuse webull-2#8
    reports, just same-day rather than "next session".

    Reinstating the defect (keying the session on ``market_date(now)`` alone,
    with no close check) makes this fail: both sides would be equal, exactly
    as measured against the real code before this test existed.
    """
    morning = broker(FakeVenue(), clock=lambda: SESSION_1_MORNING,
                     session_scoped_protective_coid=True)
    post_close = broker(FakeVenue(), clock=lambda: SESSION_1_POST_CLOSE,
                        session_scoped_protective_coid=True)
    late_evening = broker(FakeVenue(), clock=lambda: SESSION_1_LATE_EVENING,
                          session_scoped_protective_coid=True)

    coid_morning = morning._protective_coid(OCC, OPENED_AT)
    coid_post_close = post_close._protective_coid(OCC, OPENED_AT)
    coid_late_evening = late_evening._protective_coid(OCC, OPENED_AT)

    assert coid_post_close != coid_morning, (
        f"the post-close coid ({coid_post_close}) reused the still-morning "
        f"coid ({coid_morning}) -- market_date alone doesn't change until "
        f"midnight, hours after the DAY order it names already expired")
    # And every re-protect for the rest of that same evening must agree with
    # each other -- it is still one session's worth of "the order is gone,
    # place a new one", not a fresh id every cycle.
    assert coid_post_close == coid_late_evening


def test_a_same_day_post_close_protect_end_to_end_did_not_reuse_the_expired_order_id():
    """End to end, armed: a position is protected mid-morning; the same
    calendar day, minutes after the close, the venue shows nothing open (the
    DAY order expired at 16:00) and the position is re-protected. The id sent
    that evening must differ from the morning's."""
    venue1 = FakeVenue()
    morning = broker(venue1, clock=lambda: SESSION_1_MORNING,
                     session_scoped_protective_coid=True)
    reading1 = morning.protect(OCC, 2, OPENED_AT, stop_price=1.00, limit_price=0.90)
    assert reading1.is_protected
    coid_morning = venue1.placed[0]["client_order_id"]

    # Same calendar day, after the close: the DAY order is gone (expired at
    # 16:00 ET), so the open book is empty and `protect` is free to place
    # again -- the exact scenario the finding traces through `Engine.tick`
    # running unconditionally, with no market-hours gate.
    venue2 = FakeVenue(open_orders=Resp({"data": []}))
    post_close = broker(venue2, clock=lambda: SESSION_1_POST_CLOSE,
                        session_scoped_protective_coid=True)
    reading2 = post_close.protect(OCC, 2, OPENED_AT, stop_price=1.00, limit_price=0.90)

    assert reading2.is_protected
    coid_post_close = venue2.placed[0]["client_order_id"]
    assert coid_post_close != coid_morning, (
        "the same-day, post-close placement reused the morning's now-expired "
        "client_order_id -- exactly the reuse webull-2#8 reports, just hours "
        "sooner than the next session")


def test_a_weekend_and_holiday_rolled_forward_to_the_next_real_session():
    """Armed: the close-aware session must still land on the next *trading*
    day, not merely the next calendar day. A naive '+1 day' rollover would
    send Friday's post-close into Saturday -- a date the market never opens
    -- and Labor Day (7 September 2026, a holiday) into a date `session_for`
    also refuses. All three clocks below must agree on the same session: the
    next real one, Tuesday 8 September."""
    friday_close = broker(FakeVenue(), clock=lambda: FRIDAY_POST_CLOSE,
                          session_scoped_protective_coid=True)
    saturday = broker(FakeVenue(), clock=lambda: SATURDAY,
                      session_scoped_protective_coid=True)
    labor_day = broker(FakeVenue(), clock=lambda: LABOR_DAY,
                       session_scoped_protective_coid=True)
    tuesday = broker(FakeVenue(), clock=lambda: TUESDAY_MORNING,
                     session_scoped_protective_coid=True)

    coid_friday = friday_close._protective_coid(OCC, OPENED_AT)
    coid_saturday = saturday._protective_coid(OCC, OPENED_AT)
    coid_labor_day = labor_day._protective_coid(OCC, OPENED_AT)
    coid_tuesday = tuesday._protective_coid(OCC, OPENED_AT)

    assert coid_friday == coid_saturday == coid_labor_day == coid_tuesday, (
        "the weekend/holiday roll-forward did not converge on the next real "
        "trading session")


def test_a_re_protect_the_next_session_did_not_reuse_the_expired_order_id():
    """End to end, armed: day 1 places a standing sell; on day 2 the venue
    shows nothing open (day 1's DAY order expired) and the position is
    re-protected. The id sent on day 2 must differ from day 1's."""
    venue1 = FakeVenue()
    day1 = broker(venue1, clock=lambda: SESSION_1_NOW,
                 session_scoped_protective_coid=True)
    reading1 = day1.protect(OCC, 2, OPENED_AT, stop_price=1.00, limit_price=0.90)
    assert reading1.is_protected
    coid_day1 = venue1.placed[0]["client_order_id"]

    # Day 2: the open book is empty (day 1's DAY order is gone -- expired at
    # the close), so `protect` is free to place again.
    venue2 = FakeVenue(open_orders=Resp({"data": []}))
    day2 = broker(venue2, clock=lambda: SESSION_2_NOW,
                 session_scoped_protective_coid=True)
    reading2 = day2.protect(OCC, 2, OPENED_AT, stop_price=1.00, limit_price=0.90)

    assert reading2.is_protected
    coid_day2 = venue2.placed[0]["client_order_id"]
    assert coid_day2 != coid_day1, (
        "day 2's placement reused day 1's client_order_id -- exactly the "
        "reuse webull-2#8 reports")


# --------------------------------------------------------------- switch off
def test_the_session_scoped_protective_coid_switch_changed_ids_while_off():
    """Off (the default): every id is byte for byte what
    ``base.protective_client_order_id`` has always computed, with no session
    folded in at all -- named after the mistake this switch exists to avoid
    introducing before an operator arms it.

    ``WebullBroker``'s own default for ``session_scoped_protective_coid`` is
    ``False``, so a bare ``broker(venue, clock=...)`` below constructs the
    adapter exactly as every existing caller already does -- no keyword for
    the switch at all.
    """
    day1 = broker(FakeVenue(), clock=lambda: SESSION_1_NOW)   # switch left at its default
    day2 = broker(FakeVenue(), clock=lambda: SESSION_2_NOW)

    expected = protective_client_order_id(VENUE, OCC, OPENED_AT)
    assert day1._protective_coid(OCC, OPENED_AT) == expected
    assert day2._protective_coid(OCC, OPENED_AT) == expected
    assert day1._protective_coid(OCC, OPENED_AT) == day2._protective_coid(OCC, OPENED_AT), (
        "off, the coid must still be identical across sessions -- unchanged "
        "from today's behaviour")


def test_a_re_protect_the_next_session_reused_the_id_while_the_switch_is_off():
    """Measured, per the design's own fallback: with the switch off (still
    every config today), day 2's placement sends the *identical*
    client_order_id day 1's now-expired order was placed under. This is the
    bug as shipped; it is only closed once an operator arms the switch above.
    """
    venue1 = FakeVenue()
    day1 = broker(venue1, clock=lambda: SESSION_1_NOW)
    day1.protect(OCC, 2, OPENED_AT, stop_price=1.00, limit_price=0.90)
    coid_day1 = venue1.placed[0]["client_order_id"]

    venue2 = FakeVenue(open_orders=Resp({"data": []}))
    day2 = broker(venue2, clock=lambda: SESSION_2_NOW)
    day2.protect(OCC, 2, OPENED_AT, stop_price=1.00, limit_price=0.90)
    coid_day2 = venue2.placed[0]["client_order_id"]

    assert coid_day2 == coid_day1, (
        "this assertion documents the measured, still-open behaviour while "
        "the switch is off; it must flip to != once the switch is armed")


# ------------------------------------------------------------- validation kept
def test_a_naive_opened_at_still_raised_with_the_switch_armed():
    """The validation ``base.protective_client_order_id`` performs -- raising
    on a naive ``opened_at`` -- must still fire before the switch is even
    consulted, exactly as it did before this fix existed."""
    b = broker(FakeVenue(), clock=lambda: SESSION_1_NOW,
              session_scoped_protective_coid=True)
    naive = OPENED_AT.replace(tzinfo=None)

    with pytest.raises(ValueError):
        b._protective_coid(OCC, naive)
