"""Three exit-side findings were filed as 'nothing worth buying' (AC-1, critic#6).

`_refusal_code` gives an exit that cannot go out its own code, EXIT_BLOCKED,
so that a column of them is not read as a quiet tape. Its prefix check named
``NO STANDING SELL``, ``EXIT NOT SENT`` and ``EXIT NOT FILLING`` and missed:

* ``BOOK SHORT: ...`` -- the book is short a contract this bot only sells to
  close; nothing is evaluated or sent and a person has to reconcile it;
* ``the standing sell for {occ} is not repriced: ...`` -- the protective stop
  is left where it rests, at a venue that does not hold the lot;
* ``HELD ON A STALE BOOK: ...`` (WO-G) -- an exit would be priced off a quote
  older than 300 s. It withholds nothing, so it is NOT an exit blocked; it gets
  a code of its own, STALE_BOOK, rather than a false EXIT_BLOCKED.

Each case below is driven through the engine, so the string under test is the
one the engine writes and not a copy of it that can drift; the routine
sentences are checked to stay exactly where they were.
"""
import datetime as dt

import pytest

from tbot.app import _refusal_code
from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.market_calendar import ET
from tests.test_exits_and_marks import HELD, _book, _engine, _snap
from tests.test_exits_and_marks import NOW as EX_NOW
from tests.test_protection_engine import (
    NOW,
    StandingSellVenue,
    engine_with,
    ladder,  # noqa: F401 -- the fixture, by name
    resting_at,
)
from tests.test_risk_rules import quote
from tests.test_standing_sell_interlocks import _book_at

AT = dt.datetime(2026, 9, 14, 11, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 9, 18)


def _finding(findings: list[str], prefix: str) -> str:
    hit = [f for f in findings if f.startswith(prefix)]
    assert hit, f"the engine no longer says {prefix!r}: {findings}"
    return hit[0]


def test_a_book_short_refusal_was_filed_as_no_candidate():
    """The string is the engine's own: a book of -1 run through the exit stage."""
    pf = _book()
    pf.apply_fill(Fill(occ_symbol=HELD, quantity=-2, price=2.50, fees=0.04,
                       filled_at=AT - dt.timedelta(minutes=30)),
                  fill_key="an-over-sell-the-ledger-replayed")
    assert pf.positions[HELD].quantity == -1
    eng = _engine(pf, _snap([quote(occ_symbol=HELD, expiry=EXPIRY, bid=0.95,
                                   ask=1.05, delta=0.30, theta=-0.6)], AT),
                  broker=SimulatedBroker(clock=AT))
    eng._run_exits(AT, marks={HELD: 1.00},
                   snapshot=_snap([quote(occ_symbol=HELD, expiry=EXPIRY,
                                         bid=0.95, ask=1.05, delta=0.30,
                                         theta=-0.6)], AT))
    err = _finding(eng.exit_findings(), "BOOK SHORT")
    assert _refusal_code(err) == "EXIT_BLOCKED", (
        "a short book that nothing will close was filed as 'nothing worth "
        "buying'")


def test_a_standing_sell_that_was_not_repriced_was_filed_as_no_candidate(
        ladder):  # noqa: F811
    """A ratchet refused because the lot is held at another venue."""
    q = quote(bid=1.18, ask=1.22, last=1.20)
    broker = StandingSellVenue(clock=NOW, resting=resting_at(q, 0.40))
    eng = engine_with(ladder, broker, q, _book_at(q, "simulator"),
                      marks={q.occ_symbol: 1.50})
    result = eng.tick(NOW)
    err = _finding(result.errors, f"the standing sell for {q.occ_symbol} is not "
                                  f"repriced")
    assert _refusal_code(err) == "EXIT_BLOCKED"


def test_a_held_on_a_stale_book_finding_was_filed_as_no_candidate():
    """An unstamped history quote counts as older than the bound (unknown is
    not zero), so the finding fires without inventing an age."""
    unstamped = quote(occ_symbol=HELD, expiry=EXPIRY, bid=2.15, ask=2.25,
                      delta=0.30071118, theta=-0.6)

    def history(missing):
        return {HELD: unstamped} if HELD in missing else {}

    eng = _engine(_book(), None, held_quotes=history,
                  broker=SimulatedBroker(clock=EX_NOW,
                                         corrected_marks=lambda: {HELD: 1.059}))
    eng._run_exits(EX_NOW, marks={HELD: 1.059}, snapshot=None)
    err = _finding(eng.exit_findings(), "HELD ON A STALE BOOK")
    code = _refusal_code(err)
    assert code == "STALE_BOOK", code
    assert code not in ("NO_CANDIDATE", "EXIT_BLOCKED"), (
        "it withholds nothing, so it must not read as an exit that is blocked")


@pytest.mark.parametrize("err,code", [
    ("BOOK SHORT: this book holds -1 TSLA260918C00380000 at webull.",
     "EXIT_BLOCKED"),
    ("the standing sell for TSLA260918C00380000 is not repriced: the lot is "
     "held at simulator and this process is wired to webull.", "EXIT_BLOCKED"),
    ("the venue publishes no resting stop for the standing sell on "
     "TSLA260918C00380000, so it is not repriced: a replace computed against an "
     "unreadable stop could walk it down without anything noticing.",
     "EXIT_BLOCKED"),
    ("HELD ON A STALE BOOK: TSLA260918C00380000 is marked and would be sold off "
     "a quote 360s old (webull_chain), not this cycle's own book.",
     "STALE_BOOK"),
])
def test_each_message_reaches_its_own_code(err, code):
    assert _refusal_code(err) == code


@pytest.mark.parametrize("err", [
    "no strategy proposed anything this cycle",
    "inside the session-end flatten window",
    "12 contracts near spot, none at or under $250",
    # A sentence that merely CONTAINS the words must not be swept in: only the
    # engine's own prefixes count.
    "note: nothing was BOOK SHORT or HELD ON A STALE BOOK today",
    "the standing sell for TSLA260918C00380000 has FILLED at the venue",
])
def test_a_routine_refusal_is_still_no_candidate(err):
    """Requirement zero for a reporting change: nothing else moves."""
    assert _refusal_code(err) == "NO_CANDIDATE"


def test_the_new_codes_survive_the_ledgers_own_relabel(tmp_path):
    """`record_rejection` rewrites NO_CANDIDATE that names an exception; the
    codes above must reach the table as written."""
    from tbot.storage.db import connect, migrate
    from tbot.storage.trades import record_rejection

    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    now = dt.datetime(2026, 9, 28, 15, 0, tzinfo=dt.UTC)
    for err in ("BOOK SHORT: this book holds -1 X at webull.",
                "HELD ON A STALE BOOK: X is marked and would be sold off a "
                "quote 360s old (a), not this cycle's own book."):
        record_rejection(conn, as_of=now, rule_code=_refusal_code(err),
                         detail=err)
    codes = sorted(r[0] for r in conn.execute("SELECT rule_code FROM rejection"))
    assert codes == ["EXIT_BLOCKED", "STALE_BOOK"]
