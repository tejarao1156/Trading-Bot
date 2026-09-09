"""The underlying outside the regular session, and what it must never claim."""
import datetime as dt

import pytest

from tbot.data.quote import ExtendedQuote, parse_quote
from tbot.market_calendar import ET

NOW = dt.datetime(2026, 9, 9, 2, 0, tzinfo=dt.UTC)      # 22:00 ET


def _payload(**kw):
    base = {"p": 368.16, "ms": "closed", "e": True, "ep": 366.65,
            "ec": -1.51, "ecp": -0.41, "es": "After-hours",
            "ets": 1788911998900.0}
    base.update(kw)
    return {"status": 200, "data": base}


def test_the_extended_price_is_read_when_one_exists():
    """The question the chain cannot answer.

    Options stop trading at the close, so the parity-implied spot is frozen from
    16:00 until the next open while the stock keeps moving. Measured live on
    2026-09-08: closed 368.16, last traded 366.65 after hours.
    """
    q = parse_quote(_payload(), symbol="TSLA", fetched_at=NOW)
    assert q.close == pytest.approx(368.16)
    assert q.extended == pytest.approx(366.65)
    assert q.extended_change_pct == pytest.approx(-0.41)
    assert q.session == "After-hours"
    assert "After-hours" in q.describe() and "368.16" in q.describe()


def test_no_extended_session_is_none_and_never_the_close_relabelled():
    """Between roughly 20:00 and 04:00 ET nothing quotes this.

    Reporting the regular close as an extended price would invent a trade that
    did not happen -- a number that reads as information and is not.
    """
    q = parse_quote(_payload(e=False), symbol="TSLA", fetched_at=NOW)
    assert q.extended is None
    assert q.last == pytest.approx(368.16), "falls back to the close for `last`"
    assert "closed" in q.describe()
    assert "After-hours" not in q.describe()


def test_a_missing_extended_price_is_not_read_as_zero():
    """Unknown is not zero, and a zero price would print as a 100% collapse."""
    for bad in (None, 0, 0.0, "", "n/a"):
        q = parse_quote(_payload(ep=bad), symbol="TSLA", fetched_at=NOW)
        assert q.extended is None, bad


def test_a_payload_with_no_close_is_refused_entirely():
    """There is nothing to show and nothing to compare against."""
    assert parse_quote({"data": {}}, symbol="TSLA", fetched_at=NOW) is None
    assert parse_quote({}, symbol="TSLA", fetched_at=NOW) is None
    assert parse_quote({"data": {"p": None}}, symbol="TSLA", fetched_at=NOW) is None


def test_the_age_travels_with_the_price_and_stale_is_visible():
    """A price with no print behind it for an hour is context, not a quote.

    The after-hours session is thin, so an hour of silence is not an error --
    but it must be visible, because stale data shown as current is worse than
    no data at all.

    The fresh case reads at 18:02 ET. It used to read the 19:59:58 print at
    20:01:58, two minutes after US extended trading closes -- which the one-hour
    bound called fresh and which is not, so that clock encoded the very
    assumption ``test_an_after_hours_print_is_not_live_once_the_extended_session
    _closes`` now rejects. The age assertion it was written for is unchanged.
    """
    at = dt.datetime(2026, 9, 8, 22, 2, tzinfo=dt.UTC)          # 18:02 ET
    fresh = parse_quote(_payload(ets=(at.timestamp() - 120) * 1000),
                        symbol="TSLA", fetched_at=at)
    assert fresh.age_s == pytest.approx(120, abs=2)
    assert not fresh.is_stale

    old = parse_quote(_payload(), symbol="TSLA", fetched_at=NOW)
    assert old.is_stale, "a two-hour-old print must read as stale"


def test_the_vendor_keeps_its_extended_flag_true_all_night():
    """The overnight guarantee was asserted, not measured -- and it is wrong.

    This module documented that between roughly 20:00 and 04:00 Eastern "the
    vendor's own ``e`` flag goes false", so ``extended`` would be None and the
    dashboard would draw its "no trades" branch. Checked against the live
    endpoint at 01:44 ET on 2026-09-09, the response was::

        "ms":"closed","e":true,"ep":366.65,"ec":-1.51,"ecp":-0.41,
        "eu":"Sep 8, 2026, 7:59 PM EDT","es":"After-hours",
        "ets":1788911998900.4766

    The flag never drops. The vendor replays the 19:59 print all night with the
    session still labelled "After-hours", so that branch is unreachable in the
    dark and the module's absence guarantee rested entirely on a vendor
    behaviour that does not exist.

    The print is real and is the last trade there was, so it is still reported
    -- suppressing it would hide a true price behind an older close. What must
    not survive is the claim that it is *current*.
    """
    overnight = dt.datetime(2026, 9, 9, 5, 44, tzinfo=dt.UTC)   # 01:44 ET
    q = parse_quote(_payload(), symbol="TSLA", fetched_at=overnight)
    assert q.extended == pytest.approx(366.65), \
        "the vendor did not withhold it, so neither does the parser"
    assert q.is_stale, "01:44 ET is not an extended session under any reading"
    assert q.age_s > 5 * 3600


def test_an_after_hours_print_is_not_live_once_the_extended_session_closes():
    """Staleness came only from the one-hour bound, so 20:00-21:00 ET lied.

    US extended trading runs 04:00-20:00 Eastern. A print stamped 19:59:58 read
    at 20:30 is 31 minutes old, under ``STALE_AFTER_S``, so ``is_stale`` was
    False and the dashboard painted the "live" chip: "After-hours $366.65"
    in green, half an hour after the last venue that could have quoted it shut.

    A price with no venue behind it is context, not a quote, whatever its age.
    """
    after_close = dt.datetime(2026, 9, 9, 0, 30, tzinfo=dt.UTC)  # 20:30 ET
    q = parse_quote(_payload(), symbol="TSLA", fetched_at=after_close)
    assert q.age_s == pytest.approx(1801, abs=2), "under the one-hour bound"
    assert q.is_stale, "the extended session closed at 20:00 ET"
    assert "stale" in q.describe()


def test_the_extended_window_is_a_boundary_not_a_blanket():
    """Both edges of 04:00-20:00 ET, so the rule cannot be satisfied by
    marking everything stale -- a dead indicator rather than an honest one.

    Half-open, matching how the exchange calendar treats a session close: a
    print read at exactly 20:00:00 ET is already outside.
    """
    def at(hh, mm):
        when = dt.datetime(2026, 9, 8, hh, mm, tzinfo=ET)
        return parse_quote(_payload(ets=(when.timestamp() - 60) * 1000),
                           symbol="TSLA", fetched_at=when)

    assert at(3, 59).is_stale, "pre-market has not opened"
    assert not at(4, 0).is_stale
    assert not at(19, 59).is_stale
    assert at(20, 0).is_stale, "the extended close is exclusive"


def test_the_extended_timestamp_is_timezone_aware():
    """A naive datetime is an error here, not a default to UTC."""
    q = parse_quote(_payload(), symbol="TSLA", fetched_at=NOW)
    assert q.extended_at is not None and q.extended_at.tzinfo is not None


def test_the_quote_is_never_used_to_price_an_option():
    """Sources are never mixed inside one snapshot.

    Every greek in a chain is solved against that chain's own spot. Feeding a
    second provider's price into the same book is exactly the mixing that rule
    forbids -- two providers once disagreed on one day's volume by a factor of
    three. This is context, and nothing decides on it.
    """
    import ast
    import pathlib

    import tbot.app

    tree = ast.parse(pathlib.Path(tbot.app.__file__).read_text())
    reads = [n.lineno for n in ast.walk(tree)
             if isinstance(n, ast.Attribute) and n.attr == "quote"
             and isinstance(n.value, ast.Name) and n.value.id == "state"]
    assert not reads, (
        f"app.py reads state.quote at lines {reads}; it is display context and "
        f"must not reach the decision path")


def test_the_dataclass_reports_last_honestly():
    q = ExtendedQuote(symbol="TSLA", close=100.0, session="closed")
    assert q.last == 100.0 and q.age_s is None and not q.is_stale
