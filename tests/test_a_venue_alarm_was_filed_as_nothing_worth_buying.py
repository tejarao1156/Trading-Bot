"""Book-versus-venue alarms were filed under NO_CANDIDATE.

`_refusal_code` gives its own code to VENUE HALTED, DRAWDOWN HALT, VENUE FILL
and the rest, precisely so "the desk is stopped" is not buried beside "the
universe held nothing worth buying". Five alarms had no branch and fell through
to NO_CANDIDATE, and `record_rejection`'s relabel does not rescue them because
none of them carries an exception name in its second field:

* ``VENUE MISMATCH: ...`` -- the book and the venue disagree about a position;
* ``NO STANDING SELL for ... / placed for ...`` -- a position with no
  protective sell resting;
* ``EXIT NOT SENT`` / ``EXIT NOT FILLING`` -- the desk wants out and cannot;
* ``signal desk crashed: KeyError`` -- a whole proposer stage raised.

Measured read-only on the live ledger: 838 of these alarm rows sit under
NO_CANDIDATE (592 EXIT NOT SENT, 224 + 2 NO STANDING SELL, 20 EXIT NOT FILLING),
counted by the refusals endpoint as routine "nothing to buy".

Both directions: each alarm gets a code of its own, and the routine
no-candidate sentences stay exactly where they were.
"""
import pytest

from tbot.app import _refusal_code

OCC = "TSLA260925C00400000"


@pytest.mark.parametrize("err,code", [
    (f"VENUE MISMATCH: the book holds 1 {OCC} and the venue holds 0",
     "VENUE_MISMATCH"),
    ("VENUE MISMATCH: webull reports a fill for a contract the book never held",
     "VENUE_MISMATCH"),
    (f"NO STANDING SELL for {OCC}: the book carries no protective order",
     "EXIT_BLOCKED"),
    (f"NO STANDING SELL placed for {OCC}: the venue says the order was rejected",
     "EXIT_BLOCKED"),
    (f"EXIT NOT SENT: {OCC} has had its exit held back on 3 cycles",
     "EXIT_BLOCKED"),
    (f"EXIT NOT FILLING: {OCC} has had an exit order placed and not filled",
     "EXIT_BLOCKED"),
    ("signal desk crashed: KeyError", "STAGE_ERROR"),
])
def test_a_venue_alarm_was_filed_as_nothing_worth_buying(err, code):
    got = _refusal_code(err)
    assert got != "NO_CANDIDATE", (
        f"{err!r} was filed as 'nothing worth buying'")
    assert got == code


@pytest.mark.parametrize("err", [
    "no strategy proposed anything this cycle",
    "inside the session-end flatten window",
    "12 contracts near spot, none at or under $250",
])
def test_a_routine_refusal_is_still_no_candidate(err):
    """Requirement zero for a reporting change: the benign bulk of the table
    must not move, or the alarms above are buried again under new codes."""
    assert _refusal_code(err) == "NO_CANDIDATE"


def test_the_alarm_codes_survive_the_ledgers_own_relabel(tmp_path):
    """`record_rejection` rewrites NO_CANDIDATE to STAGE_ERROR when the detail
    names an exception; the codes above must reach the table as written."""
    from tbot.storage.db import connect, migrate
    from tbot.storage.trades import record_rejection

    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    import datetime as dt
    now = dt.datetime(2026, 9, 22, 15, 0, tzinfo=dt.UTC)
    err = f"EXIT NOT SENT: {OCC} has had its exit held back on 3 cycles"
    record_rejection(conn, as_of=now, rule_code=_refusal_code(err), detail=err)
    codes = [r[0] for r in conn.execute("SELECT rule_code FROM rejection")]
    assert codes == ["EXIT_BLOCKED"]
