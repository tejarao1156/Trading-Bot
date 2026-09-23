"""A naive clock decided session, expiry and flatten exits on the host's zone.

``should_exit`` and ``too_late_to_open`` both reach ``_hours_until_close``,
which calls ``now.astimezone(ET)``. On a naive datetime that does not raise: it
reads the value as *host-local* time. Only ``trading_hours_between`` -- step 6,
after expiry, the DTE floor, the session-end flatten and the price limits have
already decided -- refused a naive stamp. Measured by the audit:
``should_exit(now=datetime(2026, 9, 23, 15, 45))`` returned SESSION_END
"-45 min to close" with no exception, and ``too_late_to_open`` at a naive 15:39
returned False. CLAUDE.md: a naive datetime is an error, not a default.

No live caller passes one. The engine's ``now`` is ``datetime.now(UTC)``, and
``Engine.tick`` already raises on a naive stamp in ``market_date`` before it
reaches either function; the lab and both replays pass aware stamps, and
``option_book_replay._utc`` refuses naive ones on the way in. So the refusal
closes a contract gap and changes no decision on any path that trades.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.risk.exits import ExitReason, ExitRules, should_exit, too_late_to_open

ET = dt.timezone(dt.timedelta(hours=-4))
EXPIRY = dt.date(2026, 9, 25)
OPENED = dt.datetime(2026, 9, 23, 14, 0, tzinfo=ET)


def _rules() -> ExitRules:
    return ExitRules(cycle_seconds=60.0, expiry_close_before_end_min=30.0)


def test_should_exit_refuses_a_naive_clock_before_any_rule_reads_it():
    naive = dt.datetime(2026, 9, 23, 15, 45)
    with pytest.raises(ValueError, match="timezone-aware"):
        should_exit(now=naive, entry_price=1.0, mark=1.0, opened_at=OPENED,
                    expiry=EXPIRY, theta=-0.05, rules=_rules())
    # Every early branch, not only session end: EXPIRY and UNPRICEABLE were
    # decided on the same unread zone before step 6 could object.
    with pytest.raises(ValueError, match="timezone-aware"):
        should_exit(now=naive, entry_price=1.0, mark=None, opened_at=OPENED,
                    expiry=dt.date(2026, 9, 1), rules=_rules())


def test_too_late_to_open_refuses_a_naive_clock():
    with pytest.raises(ValueError, match="timezone-aware"):
        too_late_to_open(dt.datetime(2026, 9, 23, 15, 39), _rules())


def test_an_aware_clock_decides_exactly_as_before():
    """Requirement zero: the refusal must not touch a well-formed call."""
    aware = dt.datetime(2026, 9, 23, 15, 45, tzinfo=ET)
    for now in (aware, aware.astimezone(dt.UTC)):
        d = should_exit(now=now, entry_price=1.0, mark=1.0, opened_at=OPENED,
                        expiry=EXPIRY, theta=-0.05, rules=_rules())
        assert d.reason is ExitReason.SESSION_END, now

    assert too_late_to_open(dt.datetime(2026, 9, 23, 15, 39, tzinfo=ET),
                            _rules()) is True
    assert too_late_to_open(dt.datetime(2026, 9, 23, 12, 0, tzinfo=ET),
                            _rules()) is False
    # Outside a session there is nothing to be late for.
    assert too_late_to_open(dt.datetime(2026, 9, 26, 12, 0, tzinfo=ET),
                            _rules()) is False
