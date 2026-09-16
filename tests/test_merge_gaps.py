"""The three changes the merge audit proved had never reached main.

Each is named after the mistake. None touches the trading path -- they were
ranked below it deliberately -- but a comment asserting a safety property it
does not have is worse than no comment, and a writer with no reader is the
defect this repository names in its own rules.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import sys

import pytest

from tbot.broker.base import Fill
from tbot.risk.portfolio import Portfolio

ET_FILL = dt.datetime(2026, 9, 9, 14, 0, tzinfo=dt.UTC)


def _equity_frames(pf: Portfolio, fill: Fill, marks: dict[str, float]) -> list[float]:
    """Every equity a reader in another thread could observe during the fill."""
    seen: list[float] = []
    target = pf.apply_fill.__func__.__code__

    def trace(frame, event, _arg):
        if frame.f_code is target:
            def line(fr, ev, _a):
                if ev == "line":
                    with contextlib.suppress(Exception):
                        seen.append(pf.equity(marks))
                return line
            return line
        return None

    sys.settrace(trace)
    try:
        pf.apply_fill(fill)
    finally:
        sys.settrace(None)
    return seen


def test_selling_never_shows_the_cash_and_the_contract_at_the_same_time():
    """The exit leg overstated equity by the whole sale proceeds.

    The old comment claimed cash-first "can never manufacture room a risk rule
    would then spend". On a sell `qty` is negative, so `cash -= price*100*qty`
    CREDITS the account while the position is still on the book at its mark --
    the same defect as position-first buying, with the signs reversed, and in
    the direction that loosens every gate sized against equity.
    """
    occ = "TSLA260918C00380000"
    pf = Portfolio(starting_cash=2000.0)
    pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=5.00, fees=0.0,
                       filled_at=ET_FILL))
    marks = {occ: 6.00}
    truth = pf.equity(marks)          # 1500 cash + 600 position = 2100

    sell = Fill(occ_symbol=occ, quantity=-1, price=6.00, fees=0.0,
                filled_at=ET_FILL)
    frames = _equity_frames(pf, sell, marks)

    assert pf.equity(marks) == pytest.approx(truth), "the end state must be unchanged"
    assert frames, "the tracer saw nothing; this test would be vacuous"
    assert max(frames) <= truth + 1e-9, (
        f"equity reached ${max(frames):,.2f} during a sell whose true value is "
        f"${truth:,.2f} -- an overstatement a risk gate could spend")


def test_buying_still_never_shows_the_cash_and_the_contract_at_the_same_time():
    """The buy leg was already correct and must stay correct.

    Reordering by sign is only safe if it does not reintroduce the original
    defect on the other leg.
    """
    occ = "TSLA260918C00380000"
    pf = Portfolio(starting_cash=2000.0)
    marks = {occ: 5.00}
    buy = Fill(occ_symbol=occ, quantity=1, price=5.00, fees=0.0,
               filled_at=ET_FILL)
    frames = _equity_frames(pf, buy, marks)
    truth = pf.equity(marks)
    assert frames
    assert max(frames) <= truth + 1e-9, (
        f"equity reached ${max(frames):,.2f} against a true ${truth:,.2f}")


def test_the_comment_no_longer_claims_a_safety_it_does_not_have():
    """A false safety claim in a comment is worse than none.

    Asserted on the arithmetic rather than on prose: earlier tests in this
    repository were broken twice by line-wrapping a quoted sentence.
    """
    import inspect

    src = inspect.getsource(Portfolio.apply_fill)
    assert "can never manufacture room a risk rule would then spend" not in src, (
        "the refuted claim is still in the source")
    # The sign-ordered pair it used to assert on is gone, superseded: ordering
    # two mutations only leans the error the safe way, and the fill now
    # publishes one immutable `Book` so there is no order left to get right.
    # Asserted on the mechanism rather than on the absence of the old names,
    # because "the old thing is gone" passes just as well when the new thing
    # was never wired -- which is this repository's signature defect.
    assert "_move_cash" not in src and "_move_position" not in src, (
        "the sign-ordered fill is still here; the Book was meant to replace it")
    assert "self._book = Book(" in src, "the fill does not publish a new book"
    assert src.count("self._book =") == 1, (
        "more than one rebind: a reader can land between them, which is the "
        "whole defect the single publish exists to remove")


def test_the_opening_drive_reading_has_a_reader():
    """`app.py` wrote it every cycle and nothing declared or read it.

    An undeclared attribute is fine to write and an AttributeError to read, so
    the trap springs only when a panel finally asks -- which is exactly how 128
    cycles were lost to `'DashboardState' object has no attribute 'intraday'`.
    """
    import dataclasses

    from tbot.web.api import DashboardState

    names = {f.name for f in dataclasses.fields(DashboardState())}
    assert "opening_drive" in names
    assert "opening_drive_log" in names


def test_the_opening_drive_route_answers_before_and_after_a_reading():
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    state = DashboardState()
    client = TestClient(create_app(state))

    empty = client.get("/api/opening_drive")
    assert empty.status_code == 200
    assert empty.json()["available"] is False

    class Reading:
        at = dt.datetime(2026, 9, 9, 13, 46, tzinfo=dt.UTC)
        fires = True
        in_window = True
        direction = "up"
        move = 0.0121
        session_open = 368.08
        last = 372.53
        bar_age_s = 396.0
        why = "+1.21% from the 368.08 open clears +/-0.30%"

    state.opening_drive = Reading()
    body = client.get("/api/opening_drive").json()
    assert body["available"] is True
    assert body["fires"] is True
    assert body["direction"] == "up"
    assert body["move"] == pytest.approx(0.0121)
    assert "1.21%" in body["why"]


def test_the_opening_drive_route_is_read_only():
    """The dashboard must never be a second path to trading."""
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    client = TestClient(create_app(DashboardState()))
    for verb in (client.post, client.put, client.delete, client.patch):
        assert verb("/api/opening_drive").status_code in (404, 405)
