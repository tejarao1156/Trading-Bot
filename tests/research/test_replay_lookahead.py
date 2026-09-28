"""Regression tests for the exits-v2 research replay's minute-bar look-ahead.

docs/audit/NEXT-RL-2026-09-28.json survivors[0] (originally
FOLLOWUPS-2026-09-27.json survivors[2], "replay-lookahead"):
``minute_closes_from_spot`` stamps a minute's close with that minute's
**open**, but the price itself is drawn from a reading near the minute's
*close* boundary (``open + 60s``). Both consumers in
``option_book_replay.py`` gated visibility on ``ts <= at``, which is true for
the entire ``[open, open + 60s)`` window the bar is still forming in --
CLAUDE.md section 5: "signals fire on a bar's close," and same-bar reads are
"the most common way a backtest invents an edge." Confirmed by direct
execution in docs/audit/REPLAY-LOOKAHEAD-check-2026-09-27.md: a bar drawn
from a reading at 09:39:59 was visible to ``donchian_trend_verdict`` starting
at 09:39:00 -- 59 seconds early.

The fix adds ``_closed_before``, the one gate both consumers now share, and
gates on ``ts + 60s <= at`` -- the same "stamped by open, closed once
``now >= ts + interval``" convention :class:`tbot.data.bars.BarSeries.closed_only`
already uses on the live path (``src/tbot/data/bars.py:225-248``).
"""

from __future__ import annotations

import datetime as dt

from tbot.research.option_book_replay import (
    _closed_before,
    _rolling_sigma_1m,
    minute_closes_from_spot,
)
from tbot.risk.exits import donchian_trend_verdict

UTC = dt.UTC
_OCC_CALL = "TSLA260925C00380000"


def _flat_then_a_late_drop(base: dt.datetime,
                            ) -> list[tuple[dt.datetime, float]]:
    """Three flat 100.0 minutes, then a fourth minute whose close (90.0) is
    recorded 1 second before its own boundary -- the exact shape
    docs/audit/REPLAY-LOOKAHEAD-check-2026-09-27.md executed (a reading at
    09:39:59 for the minute that opens at 09:39:00 and closes at 09:40:00).
    """
    return [
        (base + dt.timedelta(seconds=59), 100.0),
        (base + dt.timedelta(minutes=1, seconds=59), 100.0),
        (base + dt.timedelta(minutes=2, seconds=59), 100.0),
        (base + dt.timedelta(minutes=3, seconds=59), 90.0),
    ]


def test_a_forming_minute_bar_was_visible_before_its_own_close():
    """The newest bar (opens at ``base + 3min``, closes at ``base + 4min``,
    close price 90.0) must not be usable to ``donchian_trend_verdict`` at any
    ``at`` inside ``[base + 3min, base + 4min)`` -- it has not closed yet.
    Before the fix, ``ts <= at`` let it in the instant it opened, firing the
    trend exit 59 seconds before the close it fired on was real (measured in
    docs/audit/REPLAY-LOOKAHEAD-check-2026-09-27.md).
    """
    base = dt.datetime(2026, 9, 21, 13, 39, tzinfo=UTC)
    closes = minute_closes_from_spot(_flat_then_a_late_drop(base))
    assert closes == [
        (base, 100.0),
        (base + dt.timedelta(minutes=1), 100.0),
        (base + dt.timedelta(minutes=2), 100.0),
        (base + dt.timedelta(minutes=3), 90.0),
    ]

    newest_open = base + dt.timedelta(minutes=3)
    newest_close = base + dt.timedelta(minutes=4)

    # The instant the newest bar OPENS -- 59 seconds before its own close.
    at_open = newest_open
    visible_at_open = _closed_before(closes, at_open)
    assert len(visible_at_open) == 3, (
        "a forming minute bar was visible before its own close: "
        f"{len(visible_at_open)} bars usable at {at_open}, expected 3 "
        "(the newest bar closes at "
        f"{newest_close}, not {at_open})")
    verdict_early = donchian_trend_verdict(
        occ_symbol=_OCC_CALL, closes=visible_at_open,
        opened_at=base, n=3)
    assert not verdict_early.fired, (
        "the trend exit fired on a close that had not happened yet: "
        f"{verdict_early.reason!r}")
    assert "only 3 bars" in verdict_early.reason

    # One microsecond later is still inside the forming window.
    at_almost_closed = newest_close - dt.timedelta(microseconds=1)
    assert len(_closed_before(closes, at_almost_closed)) == 3

    # The counter-case: the bar must still become visible AT its own close,
    # not be delayed past it (docs/audit/NEXT-RL-2026-09-28.json's stated
    # counter-case, generalised from session-end to every bar).
    visible_at_close = _closed_before(closes, newest_close)
    assert len(visible_at_close) == 4, (
        "a bar was still hidden at the instant of its own close")
    verdict_on_close = donchian_trend_verdict(
        occ_symbol=_OCC_CALL, closes=visible_at_close,
        opened_at=base, n=3)
    assert verdict_on_close.fired
    assert "adverse edge at 100.0000" in verdict_on_close.reason


def test_a_forming_minute_bar_inflated_the_sigma_sample_count():
    """The same ``ts <= at`` mistake, independently, in
    ``_rolling_sigma_1m``: the sample count fed to
    :attr:`tbot.risk.exits.ExitRules.trail_min_sample` must not jump the
    instant a new bar opens -- only once it closes.
    """
    base = dt.datetime(2026, 9, 21, 13, 39, tzinfo=UTC)
    closes = minute_closes_from_spot(_flat_then_a_late_drop(base))
    newest_open = base + dt.timedelta(minutes=3)
    newest_close = base + dt.timedelta(minutes=4)

    _, n_at_open = _rolling_sigma_1m(closes, newest_open, window=30)
    _, n_at_close = _rolling_sigma_1m(closes, newest_close, window=30)
    assert n_at_close > n_at_open, (
        "the sigma sample count did not grow once the newest bar actually "
        "closed -- it should not have grown any earlier either")
    assert n_at_open == 2, (
        "the still-forming bar was already counted at the moment it opened: "
        f"{n_at_open} returns usable at {newest_open}, expected 2 (3 closed "
        "bars -> 2 log returns)")
    assert n_at_close == 3


def test_a_bar_stamped_at_the_session_close_still_becomes_visible_at_its_own_close():
    """The last minute of a session (15:59 ET, or 12:59 on a 13:00 early
    close) closes at the session's own close and must still be usable there
    -- not dropped for having nowhere further to go. ``_closed_before`` uses
    ``<=``, not ``<``, at the boundary; this pins that inclusivity for the
    single minute that has no next bar to be compared against in a real
    session.
    """
    session_close = dt.datetime(2026, 9, 21, 20, 0, tzinfo=UTC)  # 16:00 ET
    last_minute_open = session_close - dt.timedelta(minutes=1)
    closes = [(last_minute_open, 123.45)]
    assert _closed_before(closes, session_close) == closes
    assert _closed_before(
        closes, session_close - dt.timedelta(microseconds=1)) == []
