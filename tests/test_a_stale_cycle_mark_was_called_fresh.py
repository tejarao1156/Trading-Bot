"""G13: a cycle's mark was dated by the cycle, not by the book it was read from.

On 17 Nov 2026 the held lots were marked off the 09:16 pre-open book for 69 cycles in a row
(book age 833 s rising to 4,933 s). ``/api/positions`` and ``/api/account`` dated each of those
marks with the CYCLE's own instant and said ``mark_stale: false``. Two more defects sat beside it:
"newer wins" compared the watch's time with the cycle's time (so a cycle that published a mark 80
minutes old replaced a watch mark seconds old), and with the watch off no row carried an age at
all. ``/api/freshness``, the cycle's own "HELD ON A STALE BOOK" finding and the database knew the
true age. CLAUDE.md section 7: "Stale data is always visibly stale."

Every test is named after the mistake. Display only: nothing here touches an exit or an order.
"""
from __future__ import annotations

import datetime as dt
import re

import pytest

from tbot.compute.freshmark import Mark
from tbot.engine import STALE_HELD_QUOTE_FINDING_S, CycleResult
from tbot.ops.health import Level
from tbot.web.api import DashboardState
from tests.test_held_watch_dashboard import (
    OCC,
    OCC2,
    WATCH_KEYS,
    _client,
    _now,
    _state,
    _watch,
)

DEAD_BOOK_S = 4800.0
"""Eighty minutes: the age of the 09:16 book at 10:36 on 17 Nov 2026."""


def _publish_cycle_from_books(state, *, cycle_age_s: float, marks: dict[str, float],
                              book_age_s: dict[str, object], lag_s: float | None = None,
                              errors: list[str] | None = None, basis: str = "recorded") -> dt.datetime:
    """Publish a cycle whose marks were read off books of the stated ages.

    ``book_age_s`` is the ``Mark.effective_age_s`` of each contract, measured at the
    ``get_marks`` call, which ran ``lag_s`` after the cycle's own instant (``None`` leaves the
    instant unpublished, as a hand-built state does). A contract missing from ``book_age_s``
    has no ``marks_detail`` row at all.
    """
    at = _now() - dt.timedelta(seconds=cycle_age_s)
    state.marks_detail = {
        occ: Mark(value=marks[occ], basis=basis, effective_age_s=age, recorded=marks[occ])
        for occ, age in book_age_s.items()}
    if lag_s is not None:
        state.marks_detail_at = at + dt.timedelta(seconds=lag_s)
    result = CycleResult(at=at, level=Level.L4_FULL, market_open=True, news_items=0, clusters=0,
                         candidates=0, errors=list(errors or []))
    state.publish_cycle(result, marks=marks, snapshot=None, clusters=[])
    return at


def _rows(state) -> dict[str, dict]:
    return {r["symbol"]: r for r in _client(state).get("/api/positions").json()}


# ======================================================================== the dating
def test_a_mark_from_a_book_eighty_minutes_old_was_dated_by_the_cycle_that_carried_it():
    """The cycle ran 40 s ago and read a book that was 4,800 s old when it asked, 20 s later.
    The watch is on but has no reading of THIS contract. The row must date the mark by its book
    (about 4,820 s old, never younger than the age the engine itself measured) and call it stale."""
    state = _state(held=(OCC, OCC2))
    at = _publish_cycle_from_books(
        state, cycle_age_s=40.0, marks={OCC: 8.75, OCC2: 6.25},
        book_age_s={OCC: DEAD_BOOK_S, OCC2: DEAD_BOOK_S}, lag_s=20.0)
    _watch(state, age_s=2.0, marks={"TSLA261016C00999000": 1.0})          # no reading of OCC, OCC2
    row = _rows(state)[OCC]
    assert row["mark_source"] == "cycle" and row["mark"] == pytest.approx(8.75)
    assert row["mark_age_s"] >= DEAD_BOOK_S, (
        f"a mark read off a book {DEAD_BOOK_S:.0f}s old was served as {row['mark_age_s']} s old: "
        "it was dated by the cycle that carried it")
    assert row["mark_age_s"] == pytest.approx(DEAD_BOOK_S + 20.0, abs=6.0)
    assert row["mark_stale"] is True
    marked = dt.datetime.fromisoformat(row["marked_at"])
    expected = at + dt.timedelta(seconds=20.0 - DEAD_BOOK_S)
    assert abs((marked - expected).total_seconds()) < 1.0, (marked, expected)
    assert "4800s old" in row["mark_basis"], row["mark_basis"]


def test_a_fresh_book_read_by_a_cycle_was_still_called_fresh():
    """The other direction: a book 10 s old read 15 s into a cycle that ran 30 s ago is a mark
    about 25 s old, and it is not stale. The fix must not paint a healthy mark as dead."""
    state = _state(held=(OCC,))
    _publish_cycle_from_books(state, cycle_age_s=30.0, marks={OCC: 1.12},
                              book_age_s={OCC: 10.0}, lag_s=15.0)
    row = _rows(state)[OCC]
    assert row["mark_source"] == "cycle"
    assert 24.0 <= row["mark_age_s"] <= 31.0, row["mark_age_s"]
    assert row["mark_stale"] is False


def test_the_cycle_mark_s_date_fell_back_to_the_cycle_when_the_read_instant_was_not_published():
    """A state that publishes no instant for the read (a hand-built one) dates the mark by the
    cycle's own instant minus the book's age. That is OLDER than the true date, never younger."""
    state = _state(held=(OCC,))
    _publish_cycle_from_books(state, cycle_age_s=30.0, marks={OCC: 1.12},
                              book_age_s={OCC: 600.0}, lag_s=None)
    row = _rows(state)[OCC]
    assert row["mark_age_s"] == pytest.approx(630.0, abs=3.0)
    assert row["mark_stale"] is True


def test_a_read_instant_in_the_future_made_a_mark_younger_than_its_own_book():
    """A clock that ran ahead (the read instant is later than now) must not make a mark look
    younger than the age the engine measured: "a measurement makes the book look older, never
    younger" (CLAUDE.md sections 2, 7)."""
    state = _state(held=(OCC,))
    _publish_cycle_from_books(state, cycle_age_s=1.0, marks={OCC: 1.12},
                              book_age_s={OCC: 500.0}, lag_s=90.0)
    row = _rows(state)[OCC]
    assert row["mark_age_s"] >= 500.0, row["mark_age_s"]
    assert row["mark_stale"] is True


# =================================================================== newer wins, per contract
def test_a_stale_cycle_mark_beat_a_fresher_watch_mark_because_the_cycle_was_newer():
    """The watch ticked 20 s ago. A cycle published 5 s ago, off a book 80 minutes old for OCC and
    10 s old for OCC2. Compared by the cycle's instant, the cycle won both. Compared by the date
    of each mark, the watch wins OCC (its mark is 24 s old, the cycle's 80 minutes) and the cycle
    keeps OCC2 (15 s old, against the watch's 24 s)."""
    state = _state(held=(OCC, OCC2))
    _publish_cycle_from_books(
        state, cycle_age_s=5.0, marks={OCC: 8.75, OCC2: 2.00},
        book_age_s={OCC: DEAD_BOOK_S, OCC2: 10.0}, lag_s=0.0)
    _watch(state, age_s=20.0, marks={OCC: 8.275, OCC2: 2.10})
    rows = _rows(state)
    assert rows[OCC]["mark_source"] == "watch", (
        f"the stale cycle mark ({rows[OCC]['mark_age_s']} s old) replaced the watch's, because "
        "the cycle published after the watch ticked")
    assert rows[OCC]["mark"] == pytest.approx(8.275)
    assert 20.0 <= rows[OCC]["mark_age_s"] <= 32.0
    assert rows[OCC2]["mark_source"] == "cycle" and rows[OCC2]["mark"] == pytest.approx(2.00)
    assert rows[OCC2]["mark_age_s"] < 24.0
    acct = _client(state).get("/api/account").json()
    assert acct["mark_source"] == "watch" and 20.0 <= acct["mark_age_s"] <= 32.0, acct


def test_the_account_priced_each_contract_off_the_fresher_dated_mark():
    """Equity is the book priced at the marks the rows show: the stale cycle mark must not leak
    into the total while the row beside it says the watch's."""
    state = _state(held=(OCC,))
    _publish_cycle_from_books(state, cycle_age_s=5.0, marks={OCC: 8.75},
                              book_age_s={OCC: DEAD_BOOK_S}, lag_s=0.0)
    c = _client(state)
    stale_equity = c.get("/api/account").json()["equity"]
    _watch(state, age_s=20.0, marks={OCC: 8.275})
    acct = c.get("/api/account").json()
    assert acct["equity"] - stale_equity == pytest.approx((8.275 - 8.75) * 100.0)


def test_a_watch_mark_beat_a_cycle_mark_that_was_newer_by_its_own_date():
    """The old test's promise, kept: the watch's mark is never allowed to be an OLDER one. The
    watch ticked 70 s ago; the cycle published 10 s ago off a book 5 s old. The cycle's mark is
    dated 15 s ago and wins."""
    state = _state()
    _watch(state, age_s=70.0, marks={OCC: 1.30})
    _publish_cycle_from_books(state, cycle_age_s=10.0, marks={OCC: 1.12},
                              book_age_s={OCC: 5.0}, lag_s=0.0)
    row = _rows(state)[OCC]
    assert row["mark"] == pytest.approx(1.12) and row["mark_source"] == "cycle"
    assert 13.0 <= row["mark_age_s"] <= 18.0


def test_a_watch_mark_the_venue_last_changed_three_hours_ago_lost_to_a_fresh_cycle_mark():
    """The other half of "the fresher dated mark wins". A watch mark whose own venue stamp is three
    hours old (it reached the reading by a bug; ``judge_held_quote`` makes it a gap) is older than
    a cycle mark read off a 10 s book, so the cycle's mark is the one shown, with its true age."""
    state = _state()
    _publish_cycle_from_books(state, cycle_age_s=30.0, marks={OCC: 1.12},
                              book_age_s={OCC: 10.0}, lag_s=15.0)
    _watch(state, age_s=0.5, marks={OCC: 1.30}, quote_age_s=3 * 3600.0)
    row = _rows(state)[OCC]
    assert row["mark_source"] == "cycle" and row["mark"] == pytest.approx(1.12)
    assert row["mark_age_s"] < 60.0 and row["mark_stale"] is False


def test_a_cycle_mark_with_no_known_date_beat_a_watch_mark_that_had_one():
    """A mark whose book age is unknown cannot be said to be newer than a mark that has a
    measured date. The watch's wins and says how old it is."""
    state = _state()
    _publish_cycle_from_books(state, cycle_age_s=5.0, marks={OCC: 1.12}, book_age_s={}, lag_s=0.0)
    _watch(state, age_s=20.0, marks={OCC: 1.30})
    row = _rows(state)[OCC]
    assert row["mark_source"] == "watch" and row["mark"] == pytest.approx(1.30)


# ================================================================================ unknown age
@pytest.mark.parametrize("age", [None, float("nan"), float("inf"), -5.0, "soon"])
def test_a_cycle_mark_with_no_known_age_was_called_fresh(age):
    """A detail row with no usable age (none, NaN, infinite, negative, not a number) and a mark
    with no detail row at all are both stale with an unknown age, never fresh."""
    state = _state(held=(OCC, OCC2))
    _publish_cycle_from_books(
        state, cycle_age_s=5.0, marks={OCC: 1.12, OCC2: 2.00},
        book_age_s={OCC: age}, lag_s=0.0)               # OCC2 has no detail row at all
    rows = _rows(state)
    for occ in (OCC, OCC2):
        assert rows[occ]["mark"] is not None
        assert rows[occ]["mark_age_s"] is None, (occ, rows[occ]["mark_age_s"])
        assert rows[occ]["mark_stale"] is True, f"{occ}: an unknown age was called fresh"
        assert rows[occ]["marked_at"] is None
        assert "unknown" in rows[occ]["mark_basis"]
    acct = _client(state).get("/api/account").json()
    assert acct["mark_stale"] is True and acct["mark_age_s"] is None


def test_an_unpriced_lot_was_given_a_mark_age_it_never_had():
    """A lot with no mark at all has nothing to date: its row says so and carries no stale
    flag for a mark that does not exist. ``unpriceable`` on the account names it."""
    state = _state(held=(OCC, OCC2))
    _publish_cycle_from_books(state, cycle_age_s=5.0, marks={OCC: 1.12},
                              book_age_s={OCC: 10.0}, lag_s=0.0)
    row = _rows(state)[OCC2]
    assert row["mark"] is None
    assert row["mark_age_s"] is None and row["mark_stale"] is None
    acct = _client(state).get("/api/account").json()
    assert 0.0 <= acct["mark_age_s"] < 30.0 and acct["mark_stale"] is False


# ================================================================================ account
def test_the_account_called_its_equity_fresh_when_its_marks_came_from_a_dead_book():
    """``/api/account`` copies the oldest row's age. The oldest mark here is 80 minutes old, so
    the account is, and it is stale, with the watch on and with it off."""
    for watch_on in (False, True):
        state = _state(held=(OCC, OCC2))
        _publish_cycle_from_books(
            state, cycle_age_s=40.0, marks={OCC: 8.75, OCC2: 6.25},
            book_age_s={OCC: DEAD_BOOK_S, OCC2: 12.0}, lag_s=20.0)
        if watch_on:
            _watch(state, age_s=2.0, marks={"TSLA261016C00999000": 1.0})   # reads neither lot
        acct = _client(state).get("/api/account").json()
        assert acct["mark_age_s"] >= DEAD_BOOK_S, (watch_on, acct["mark_age_s"])
        assert acct["mark_stale"] is True, (
            f"watch_on={watch_on}: equity priced off a dead book was called fresh")
        assert acct["mark_source"] == "cycle"
        assert acct["marked_at"] is not None


def test_the_account_of_a_fresh_book_was_called_stale():
    """The other direction: every mark read off a book 10 s old is a fresh account."""
    state = _state(held=(OCC, OCC2))
    _publish_cycle_from_books(
        state, cycle_age_s=30.0, marks={OCC: 1.12, OCC2: 2.00},
        book_age_s={OCC: 10.0, OCC2: 10.0}, lag_s=15.0)
    acct = _client(state).get("/api/account").json()
    assert acct["mark_stale"] is False and acct["mark_age_s"] < 40.0


# =============================================================================== the watch off
def test_with_the_watch_off_a_mark_from_a_dead_book_carried_no_age():
    """No watch ever published. The row still carries the age keys and says the mark is 80
    minutes old and stale. It used to carry none, so the page drew the mark with no age."""
    state = _state()
    assert state.watch is None
    _publish_cycle_from_books(state, cycle_age_s=5.0, marks={OCC: 8.75},
                              book_age_s={OCC: DEAD_BOOK_S}, lag_s=0.0)
    row = _rows(state)[OCC]
    assert set(row) >= WATCH_KEYS, f"missing {sorted(WATCH_KEYS - set(row))}"
    assert row["mark_source"] == "cycle" and row["mark_stale"] is True
    assert row["mark_age_s"] >= DEAD_BOOK_S
    assert row["received_at"] is None and row["quote_stamp"] is None and row["quote_age_s"] is None


def test_the_watch_off_and_the_watch_on_agreed_about_a_cycle_mark():
    """Switching the watch on must not change what is said about a mark the watch did not
    replace: same age, same flag, same source."""
    off = _state()
    on = _state()
    for s in (off, on):
        _publish_cycle_from_books(s, cycle_age_s=40.0, marks={OCC: 8.75},
                                  book_age_s={OCC: DEAD_BOOK_S}, lag_s=20.0)
    _watch(on, age_s=2.0, marks={"TSLA261016C00999000": 1.0})
    a, b = _rows(off)[OCC], _rows(on)[OCC]
    assert (a["mark_source"], a["mark_stale"]) == (b["mark_source"], b["mark_stale"])
    assert a["mark_age_s"] == pytest.approx(b["mark_age_s"], abs=3.0)


# ============================================================ the row and the engine agree
def test_the_positions_row_and_the_stale_book_finding_disagreed():
    """The cycle's own finding says a lot is "marked and would be sold off a quote N s old" once N
    passes ``STALE_HELD_QUOTE_FINDING_S``. Every lot such a finding names must read stale on its
    row. The finding's N is the VENDOR STAMP's age and the row's age is the BOOK's
    (``Mark.effective_age_s``): they are two measurements, and on 17 Nov 2026 they read 4,929 s
    and 4,832 s for the same lot. So the books here are NOT aged to the finding's figure: only
    the stale flag is held to agree. (The boundary lot is quoted at 301 s against a 296 s book:
    under the finding's threshold by its book, over it by its stamp, and stale by the row's own
    rule either way.)"""
    state = _state(held=(OCC, OCC2))
    findings = [
        f"HELD ON A STALE BOOK: {OCC} is marked and would be sold off a quote 4929s old "
        f"(history quoted 4929s ago), not this cycle's own book.",
        f"HELD ON A STALE BOOK: {OCC2} is marked and would be sold off a quote "
        f"{STALE_HELD_QUOTE_FINDING_S + 1:.0f}s old (history quoted "
        f"{STALE_HELD_QUOTE_FINDING_S + 1:.0f}s ago), not this cycle's own book.",
    ]
    _publish_cycle_from_books(
        state, cycle_age_s=40.0, marks={OCC: 8.75, OCC2: 6.25},
        book_age_s={OCC: 4832.0, OCC2: STALE_HELD_QUOTE_FINDING_S - 4.0}, lag_s=20.0,
        errors=findings)
    rows = _rows(state)
    named = 0
    for text in findings:
        m = re.match(r"HELD ON A STALE BOOK: (\S+) is marked and would be sold off a quote (\d+)s old",
                     text)
        occ = m.group(1)
        named += 1
        assert rows[occ]["mark_stale"] is True, f"{occ}: the cycle said stale, the row said fresh"
    assert named == 2


def test_a_shifted_mark_was_dated_by_the_age_the_engine_gave_it():
    """A corrected ("shifted") mark carries the age of the spot it was corrected to
    (``Mark.effective_age_s``, the engine's own definition). The row uses that age and says the
    basis; it does not invent a second one."""
    state = _state()
    _publish_cycle_from_books(state, cycle_age_s=30.0, marks={OCC: 1.12},
                              book_age_s={OCC: 8.0}, lag_s=15.0, basis="shifted")
    row = _rows(state)[OCC]
    assert 22.0 <= row["mark_age_s"] <= 28.0
    assert "corrected to a spot print" in row["mark_basis"]


def test_a_shifted_mark_s_hover_text_called_the_correction_spot_a_book():
    """For a shifted mark ``effective_age_s`` is the age of the spot the mark was corrected to, not
    of the book. The hover text must not say "a book that was Ns old" about it: it says what the
    number is the age of, by basis. A recorded mark says it was priced off a book."""
    state = _state(held=(OCC, OCC2))
    _publish_cycle_from_books(state, cycle_age_s=30.0, marks={OCC: 1.12, OCC2: 2.0},
                              book_age_s={OCC: 8.0, OCC2: 8.0}, lag_s=15.0)
    state.marks_detail = {
        OCC: Mark(value=1.12, basis="shifted", effective_age_s=8.0, recorded=1.10),
        OCC2: Mark(value=2.0, basis="recorded", effective_age_s=8.0, recorded=2.0)}
    state.marks_detail_at = _now() - dt.timedelta(seconds=15.0)
    result = CycleResult(at=_now() - dt.timedelta(seconds=30.0), level=Level.L4_FULL,
                         market_open=True, news_items=0, clusters=0, candidates=0)
    state.publish_cycle(result, marks={OCC: 1.12, OCC2: 2.0}, snapshot=None, clusters=[])
    rows = _rows(state)
    assert "corrected to a spot print that was 8s old when the cycle read it" in rows[OCC]["mark_basis"], \
        rows[OCC]["mark_basis"]
    assert "a book that was" not in rows[OCC]["mark_basis"], rows[OCC]["mark_basis"]
    assert "priced off a book that was 8s old when the cycle read it" in rows[OCC2]["mark_basis"], \
        rows[OCC2]["mark_basis"]


def test_a_mark_with_no_cycle_to_date_it_was_called_neither_fresh_nor_stale():
    """A row that has a mark before any cycle has published (a hand-built state, or a view read
    before the first publish) has no instant to date it by. Unknown is stale, never ``None``, and
    never fresh."""
    state = _state(held=(OCC,))
    state.marks = {OCC: 1.12}
    assert state.view.at is None
    row = _rows(state)[OCC]
    assert row["mark"] == pytest.approx(1.12)
    assert row["mark_age_s"] is None and row["marked_at"] is None
    assert row["mark_stale"] is True, "a mark with no cycle to date it was left with an unknown flag"
    acct = _client(state).get("/api/account").json()
    assert acct["mark_stale"] is True and acct["mark_age_s"] is None


# ============================================================ a torn read of the detail and its instant
class _TornState(DashboardState):
    """A state whose writer fires, once, right after the FIRST of the two reads that make a view's
    detail and its instant: ``get_marks``'s own writes, in its own order (detail, then instant).

    There is only one gap between the two reads whichever of them comes first, so firing there
    forces the one interleaving that matters: a writer between the reader's two reads.
    """

    def __getattribute__(self, name):
        value = object.__getattribute__(self, name)
        if name in ("marks_detail", "marks_detail_at"):
            d = object.__getattribute__(self, "__dict__")
            if d.get("_armed"):
                d["_armed"] = False
                object.__setattr__(self, "marks_detail", d["_next_detail"])       # W1
                object.__setattr__(self, "marks_detail_at", d["_next_at"])        # W2
        return value


def test_a_torn_read_dated_a_mark_younger_than_its_book():
    """The writer sets the detail and then its instant. A reader that read the detail FIRST and the
    instant LATER, with a write between, paired the OLD ages with the NEW instant: a mark whose
    book was 80 s old was dated 20 s old (the reviewer's probe, 17 Nov 2026). The instant is read
    first, so every interleaving pairs the instant with ages that are the same or newer, and dates
    the mark older or the same, never younger."""
    from tbot.web.api import _capture_view, _cycle_mark_date

    now = _now()
    old_at, new_at = now - dt.timedelta(seconds=70), now - dt.timedelta(seconds=10)
    old = Mark(value=1.0, basis="recorded", effective_age_s=10.0, recorded=1.0)
    new = Mark(value=1.0, basis="recorded", effective_age_s=5.0, recorded=1.0)
    truth = {id(old): old_at - dt.timedelta(seconds=10.0),     # the book each detail really read
             id(new): new_at - dt.timedelta(seconds=5.0)}

    state = _state()
    state.record_cycle(CycleResult(at=now - dt.timedelta(seconds=80), level=Level.L4_FULL,
                                   market_open=True, news_items=0, clusters=0, candidates=0))
    state.marks = {OCC: 1.0}
    state.marks_detail = {OCC: old}
    state.marks_detail_at = old_at
    state.__class__ = _TornState
    state.__dict__["_next_detail"] = {OCC: new}
    state.__dict__["_next_at"] = new_at
    state.__dict__["_armed"] = True
    view = _capture_view(state, reads=1)
    served = view.marks_detail[OCC]
    dated, _ = _cycle_mark_date(view, OCC, now)
    assert not state.__dict__["_armed"], "the writer never fired: the test forced nothing"
    assert dated <= truth[id(served)], (
        f"a torn read dated the book {(now - dated).total_seconds():.0f}s old when it was "
        f"{(now - truth[id(served)]).total_seconds():.0f}s old: younger than its own book")


# ========================================================================== the page
def test_the_page_drew_a_mark_from_a_dead_book_without_saying_how_old_it_was(tmp_path):
    """The real renderer in node, on the real endpoint's rows. A cycle mark from a book 80
    minutes old is drawn with its age and as old (not "live"); a cycle mark whose age is unknown is
    drawn as "age unknown" and stale; a fresh cycle mark is drawn with its age and not as old; a
    lot with no mark at all is drawn "no price" and nothing else."""
    from tests.page_harness import js, run_page

    occs = (OCC, OCC2, "TSLA261016C00370000", "TSLA261016C00380000")
    state = _state(held=occs)
    _publish_cycle_from_books(
        state, cycle_age_s=30.0, marks={OCC: 8.75, OCC2: 6.25, occs[2]: 3.0},
        book_age_s={OCC: DEAD_BOOK_S, OCC2: None, occs[2]: 10.0}, lag_s=15.0)
    rows = _rows(state)

    def drawn(symbol: str) -> str:
        return run_page(f"""
          renderPositions([{js(rows[symbol])}], {{available:true}}, null, null, null);
          __out=__els["positions"].innerHTML;
        """, tmp_path=tmp_path)

    dead, unknown, fresh, unpriced = (drawn(s) for s in occs)
    assert re.search(r'color:var\(--warn\)"[^>]*>1 h 20 min old</span>', dead), dead[-500:]
    assert "live " not in dead
    assert re.search(r'color:var\(--warn\)"[^>]*>age unknown</span>', unknown), unknown[-500:]
    assert re.search(r'font-size:9\.5px" title="[^"]*">\d+ s</span>', fresh), fresh[-500:]
    assert "no price" in unpriced and "age unknown" not in unpriced, unpriced[-500:]
