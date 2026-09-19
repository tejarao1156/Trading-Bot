"""The header said 15 minutes about a price that was six and a half hours old.

`data_age_s` is `ASSUMED_DELAY_S` on every source this bot reads -- a hardcoded
900.0, stamped whether the market is open or shut. Measured on the live store:
`age_is_measured` is 0 on all 6,015 chain snapshots ever taken, and
`nasdaq_chain.data_age_s` is the literal constant 900 on all 5,275 of its rows.

At 22:21 ET on 2026-09-18 the header chip read **"TSLA $364.37 (15m old)"**
while that exact price had been frozen since the 16:00 close -- identical on
eight consecutive snapshots. The prices were 6.4 hours old. Understated 25x, in
the one element whose whole job is:

    "Stale data is always visibly stale. A dashboard that looks fine while the
     feed is dead is worse than one that is obviously broken."

An assumed delay cannot give a true age. It CANNOT be younger than the last
moment the market traded, and that is knowable from the exchange calendar.

Every test here is named after the way that goes wrong.
"""
import datetime as dt
import pathlib

from tbot.market_calendar import ET
from tbot.web.api import _age_at_least_s


class _Snap:
    data_age_s = 900.0
    age_is_measured = False
    assumed_delay_s = 900.0


def test_after_the_close_the_age_is_not_still_fifteen_minutes():
    """The defect, at the hour it was found."""
    now = dt.datetime(2026, 9, 18, 22, 21, tzinfo=ET)
    age = _age_at_least_s(_Snap(), now)
    assert age > 6 * 3600, (
        f"the book reads {age/60:.0f} minutes old at 22:21 ET; the market "
        "closed at 16:00 and nothing has traded since")


def test_inside_the_session_nothing_changes():
    """Load-bearing. During trading hours the assumed delay IS the best answer,
    and a floor that moved here would change what the freshness panel and every
    staleness read report while the bot is actually trading."""
    now = dt.datetime(2026, 9, 18, 13, 0, tzinfo=ET)
    assert _age_at_least_s(_Snap(), now) == 900.0


def test_a_weekend_is_counted_in_days_not_minutes():
    """Sunday noon is two days from Friday's close, not fifteen minutes."""
    now = dt.datetime(2026, 9, 20, 12, 0, tzinfo=ET)
    assert _age_at_least_s(_Snap(), now) > 40 * 3600


def test_a_measured_age_is_never_floored():
    """A source that publishes a real timestamp has told the truth already.
    Flooring it would substitute a guess for a measurement -- the exact
    inversion of the bug."""
    class Measured(_Snap):
        age_is_measured = True
        data_age_s = 42.0

    now = dt.datetime(2026, 9, 18, 22, 21, tzinfo=ET)
    assert _age_at_least_s(Measured(), now) == 42.0


def test_a_missing_age_stays_missing_rather_than_becoming_a_number():
    """Unknown is not zero, and it is not a floor either."""
    class NoAge(_Snap):
        data_age_s = None

    assert _age_at_least_s(NoAge(), dt.datetime(2026, 9, 18, 22, 21, tzinfo=ET)) is None
    assert _age_at_least_s(None, dt.datetime(2026, 9, 18, 22, 21, tzinfo=ET)) is None


def test_the_header_reads_the_floor_and_admits_it_is_a_floor():
    """Served and rendered. A value with no reader is not a fix."""
    page = pathlib.Path("src/tbot/web/static/index.html").read_text()
    chip = page[page.index('No live source answered'):][:1400]
    assert "age_at_least_s" in chip, "the header still reads the assumed age"
    assert "age_is_measured" in chip, \
        "the header does not distinguish a measured age from a floor"
    # Hours rendered as hours: "384m old" is technically true and useless.
    assert "3600" in chip and "86400" in chip, \
        "a six-hour age would still be printed in minutes"


def test_the_api_serves_it():
    import ast
    src = pathlib.Path("src/tbot/web/api.py").read_text()
    assert '"age_at_least_s"' in src
    # And the helper is real, not a stub.
    tree = ast.parse(src)
    fn = [n for n in ast.walk(tree)
          if isinstance(n, ast.FunctionDef) and n.name == "_age_at_least_s"]
    assert fn, "the helper is gone"
    assert len(fn[0].body) > 3, "the helper has been hollowed out"
