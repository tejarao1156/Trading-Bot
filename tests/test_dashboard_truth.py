"""Two ways the dashboard misled the operator, and the guards against both.

1. **The displayed profit target was not the one that fires.**
   ``/api/positions`` recomputed it every request as ten times the *current*
   round-trip friction, so it wandered with the spread, while ``should_exit``
   closes on a fixed ``+target_fraction`` from entry. Measured on the position
   this bot actually held on 2026-09-10 -- entry $2.52 at 09:46 ET, exited on
   TARGET at 10:17 with the engine's own detail string ``"+55% against a +50%
   target"`` -- the trigger was $3.78 and the panel showed $3.02, $3.52 and
   $3.22 as the spread moved. At a $3.52 mark it drew a full progress bar and
   "to go: $0.00" with $26 a contract still to come.

2. **The page was never guaranteed to be one cycle.** ``app.py`` publishes a
   cycle as four separate rebinds; every handler here read the parts one at a
   time, and the page fires fifteen requests per refresh straight through the
   window between the first rebind and the last.

Every test below is named after the mistake it reproduces.
"""
import ast
import dataclasses
import datetime as dt
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tbot.broker.base import Fill
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.risk.exits import ExitReason, ExitRules, should_exit
from tbot.risk.portfolio import Portfolio
from tbot.web.api import (
    CycleView,
    DashboardState,
    _capture_view,
    _trigger_cent,
    create_app,
)

API = Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "api.py"
INDEX = (Path(__file__).resolve().parents[1] / "src" / "tbot" / "web"
         / "static" / "index.html")

# The live trade of 2026-09-10, read out of the bot's own ledger.
ENTRY = 2.52
HELD = "TSLA260918C00385000"
OPENED = dt.datetime(2026, 9, 10, 9, 46, tzinfo=ET)
NOW = dt.datetime(2026, 9, 10, 10, 10, tzinfo=ET)


def _cycle(**kw) -> CycleResult:
    base = dict(at=NOW, level=Level.L4_FULL, market_open=True,
                news_items=30, clusters=0, chain_contracts=0, candidates=3)
    base.update(kw)
    return CycleResult(**base)


@pytest.fixture()
def held_state(snapshot):
    """A state holding the 2026-09-10 position at its real entry price."""
    st = DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": False,
                "daily_friction_budget_fraction": 0.025},
        portfolio=Portfolio(starting_cash=5000.0),
        snapshot=snapshot,
    )
    st.portfolio.apply_fill(Fill(
        occ_symbol=HELD, quantity=1, price=ENTRY, fees=0.0375,
        filled_at=OPENED, spread_at_fill=0.07))
    st.marks = {HELD: 3.52}
    return st


@pytest.fixture()
def held_client(held_state):
    return TestClient(create_app(held_state))


# ------------------------------------------------------- (1) the real target
def _exit_at(mark: float, rules: ExitRules | None = None) -> ExitReason:
    """What the engine would do at this mark, on the real position."""
    return should_exit(now=NOW, entry_price=ENTRY, mark=mark, opened_at=OPENED,
                       expiry=dt.date(2026, 9, 18), theta=-0.40,
                       rules=rules or ExitRules()).reason


def test_the_displayed_target_is_the_one_that_fires(held_client):
    """The number shown is a price at which ``should_exit`` returns TARGET.

    Asserted through the exit rules themselves rather than against a constant,
    so the panel and the exit path cannot drift apart without this failing --
    which is the entire defect: the panel was showing ten times the current
    friction, a number no code in the exit path has ever compared a mark to.
    """
    row = held_client.get("/api/positions").json()[0]
    assert _exit_at(row["target_price"]) is ExitReason.TARGET
    # round(), because 3.78 - 0.01 is 3.7700000000000005 in binary floating point; the cent
    # below the trigger is 3.77.
    assert _exit_at(round(row["target_price"] - 0.01, 2)) is not ExitReason.TARGET
    # +50% of a $2.52 entry, to the cent, in the direction that fires. It was 3.79 until the
    # ladder fired AT its edge (21 Nov 2026, EDGE_TOLERANCE): 2.52 * 1.5 is exactly 3.78, and
    # 3.78 gave 0.4999999999999999 and held. The page follows the engine, so it says 3.78.
    assert row["target_price"] == pytest.approx(3.78)
    assert row["target_fraction"] == ExitRules().target_fraction


def test_a_target_rounded_to_the_nearest_cent_is_a_price_that_does_not_fire():
    """"Rounded to the nearest tick, so it rested forever" -- on the screen.

    House rule 4 is about a limit that never fills. The same arithmetic on a
    displayed target produces an operator watching the mark reach the printed
    number and waiting for an exit that cannot come, which is precisely the
    complaint this endpoint was fixed for, one cent smaller.

    A $1.11 entry has an exact +50% target of $1.6650. The nearest cent is
    $1.66, which is 0.45 of a cent under the trigger and holds. (A $2.52 entry
    was the second case here until 21 Nov 2026: its +50% target is exactly
    $3.78, which gave 0.4999999999999999 and held, and the ladder now fires AT
    its edge, ``EDGE_TOLERANCE``, so $3.78 is the trigger and not a miss; the
    exact edges are pinned in ``tests/test_a_mark_at_exactly_the_ladder_target_
    missed_the_target.py``.)
    """
    rules = ExitRules()
    for entry, nearest in ((1.11, 1.66),):
        assert should_exit(
            now=NOW, entry_price=entry, mark=nearest, opened_at=OPENED,
            expiry=dt.date(2026, 9, 18), theta=-0.40,
            rules=rules).reason is not ExitReason.TARGET
        shown = _trigger_cent(entry, rules.target_fraction, up=True)
        assert shown == pytest.approx(nearest + 0.01)
        assert should_exit(
            now=NOW, entry_price=entry, mark=shown, opened_at=OPENED,
            expiry=dt.date(2026, 9, 18), theta=-0.40,
            rules=rules).reason is ExitReason.TARGET


def test_the_displayed_stop_is_a_price_that_fires_too():
    """The stop rounds the other way, for the same reason.

    A stop closes at ``change <= -stop_fraction``, so the cent shown has to be
    at or below the trigger. Rounding it up would print a price at which the
    position is still held.
    """
    rules = ExitRules()
    shown = _trigger_cent(ENTRY, rules.stop_fraction, up=False)
    assert _exit_at(shown) is ExitReason.STOP
    assert _exit_at(shown + 0.01) is not ExitReason.STOP


def test_the_target_does_not_wander_when_the_spread_moves(held_state, snapshot):
    """It moved $3.02 -> $3.52 -> $3.22 on one live position within minutes.

    Ten times friction is ten times *this instant's* spread, and the spread on
    the 2026-09-10 position was $0.07 at entry and $0.10 at exit. The trigger
    moved not at all, and now neither does the panel.
    """
    client = TestClient(create_app(held_state))
    first = client.get("/api/positions").json()[0]

    # The same book with the held contract's spread widened. The
    # friction-derived figure moves by the full amount of the change, and
    # ``$2.52 + 10 * friction / 100`` is exactly how the three wandering numbers
    # above were produced.
    held_quote = next(q for q in snapshot.quotes if q.occ_symbol == HELD)
    widened = tuple(
        dataclasses.replace(q, bid=max(0.01, q.bid - 0.25), ask=q.ask + 0.25)
        if q.occ_symbol == HELD else q
        for q in snapshot.quotes
    )
    assert held_quote.round_trip_friction() is not None
    held_state.snapshot = dataclasses.replace(snapshot, quotes=widened)
    second = client.get("/api/positions").json()[0]

    assert second["target_price"] == first["target_price"]
    assert second["friction"] != first["friction"], \
        "the fixture did not actually move the spread; the test proves nothing"
    assert second["cost_floor_price"] != first["cost_floor_price"], \
        "the friction-derived figure is meant to move; only the trigger is fixed"


def test_progress_is_measured_against_the_trigger_not_the_cost_floor(held_client):
    """At a $3.52 mark the bar read 100% with $0.26 a share still to run.

    ``(3.52 - 2.52) / (3.78 - 2.52)`` is 79%, and 79% is what an operator has to
    see if "the exit is not coming yet" is to be distinguishable from "the exit
    is stuck".
    """
    row = held_client.get("/api/positions").json()[0]
    # 0.787 and 0.27 while the page showed 3.79 (the engine missed the exact +50% edge of a $2.52
    # entry until 21 Nov 2026); the trigger is 3.78, so (3.52 - 2.52) / (3.78 - 2.52) is 0.794.
    assert row["progress"] == pytest.approx(0.794, abs=0.003)
    assert row["target_price"] - row["mark"] == pytest.approx(0.26, abs=0.005)


def test_the_cost_floor_is_never_labelled_as_the_target(held_client):
    """Ten times friction is the gate on *buying*, and it is kept as that.

    R6 rejects a trade whose friction exceeds a tenth of its target. That is a
    fact about the entry, nothing in the exit path compares a mark against it,
    and it had the column heading "Target".
    """
    row = held_client.get("/api/positions").json()[0]
    assert "+50%" in row["target_basis"]
    assert "friction" not in row["target_basis"]
    assert "friction" in row["cost_floor_basis"]
    assert "not an exit trigger" in row["cost_floor_basis"]
    assert row["cost_floor_price"] != row["target_price"]
    assert row["cost_floor_clears"] in (True, False)


def test_an_unmeasured_friction_is_not_a_cost_floor_of_zero(held_state):
    """No quote for the contract is no measurement of its spread.

    A zero here renders as "the target clears the cost of the round trip" on no
    evidence at all, which is the optimistic silent assumption rule 2 forbids.
    The trigger is unaffected, because the trigger never needed the book.
    """
    held_state.snapshot = None
    row = TestClient(create_app(held_state)).get("/api/positions").json()[0]
    assert row["friction"] is None
    assert row["cost_floor_price"] is None
    assert row["cost_floor_gain"] is None
    assert row["cost_floor_clears"] is None
    assert row["target_price"] == pytest.approx(3.78)


def test_the_stop_and_the_clock_are_shown_because_they_fire_too(held_client):
    """Of the five exits in this bot's ledger, two were TARGET, two TIME, one STOP.

    Five is far below the thirty-observation floor and is a count, not a rate.
    It is the reason the panel shows more than one exit, not a claim about how
    often each fires.
    """
    row = held_client.get("/api/positions").json()[0]
    assert row["stop_price"] == pytest.approx(ENTRY * (1 - ExitRules().stop_fraction))
    assert row["max_hold_hours"] == ExitRules().max_hold_hours
    assert row["hours_held"] is not None and row["hours_held"] > 0


def test_the_panel_reads_the_engines_rules_when_the_engine_publishes_them(held_state):
    """``ExitRules()`` here and ``self.exit_rules`` there is two sources.

    They are identical today -- ``app.build`` constructs its ``Engine`` without
    an ``exit_rules`` argument, so the engine holds the same defaults -- and
    "identical today" is exactly the reasoning that produced the wandering
    target. When the engine publishes its rules the panel follows them.
    """
    held_state.exit_rules = ExitRules(target_fraction=0.30, stop_fraction=0.40)
    row = TestClient(create_app(held_state)).get("/api/positions").json()[0]
    assert row["target_price"] == pytest.approx(3.28)   # 2.52 * 1.30 = 3.276
    assert row["stop_price"] == pytest.approx(1.51)     # 2.52 * 0.60 = 1.512
    assert "+30%" in row["target_basis"]
    assert "the engine's own rules" in row["target_basis"]


def test_a_position_with_no_mark_still_states_its_trigger(held_state):
    """An unpriceable position is the one most in need of a plan.

    ``progress`` is None because it cannot be measured; the trigger is not,
    because it never depended on a mark.
    """
    held_state.marks = {}
    row = TestClient(create_app(held_state)).get("/api/positions").json()[0]
    assert row["mark"] is None
    assert row["progress"] is None
    assert row["target_price"] == pytest.approx(3.78)


# ---------------------------------------------------------- (2) the CycleView
def test_a_torn_publish_is_never_served_as_one_cycle(snapshot):
    """Cycle N's log beside cycle N-1's book, reported as agreeing.

    ``app.py`` rebinds the cycle first and the book third, so a request landing
    between the two reads a cycle that priced one book against a different one.
    Detected on the counts the cycle records of the very objects rebound beside
    it: live on 2026-09-10 those moved 4858 -> 2390 between consecutive cycles.
    """
    st = DashboardState(snapshot=snapshot)
    st.record_cycle(_cycle(chain_contracts=len(snapshot.quotes) + 11))
    view = st.view
    assert view.parts_agree is False
    assert str(len(snapshot.quotes)) in view.disagreement
    assert str(len(snapshot.quotes) + 11) in view.disagreement


def test_a_cluster_count_from_the_wrong_cycle_is_caught(snapshot):
    """The clusters are the *last* of the four rebinds and so the most exposed.

    The news panel prints "N in the last 24h" from one binding and clips it with
    a ceiling read from another.
    """
    st = DashboardState(snapshot=snapshot, clusters=[])
    st.record_cycle(_cycle(chain_contracts=len(snapshot.quotes), clusters=309))
    view = st.view
    assert view.parts_agree is False
    assert "309" in view.disagreement


def test_a_carried_forward_book_is_reported_as_older_not_as_torn(snapshot):
    """A cycle that fetched no chain keeps the last good book on purpose.

    ``Engine.last_snapshot`` is only reassigned when a snapshot arrives, so this
    is the engine degrading as designed. Calling it a torn read would cry wolf;
    saying nothing would show yesterday's book under today's cycle.
    """
    st = DashboardState(snapshot=snapshot)
    st.record_cycle(_cycle(chain_contracts=0))
    view = st.view
    assert view.parts_agree is True
    assert view.snapshot_is_current is False


def test_one_request_cannot_read_two_cycles(snapshot):
    """~33 read sites, one per attribute, each free to land in a different cycle.

    ``/api/blockers`` multiplies four factors and names the smallest, and it
    read ``state.snapshot`` twice -- once for the data factor and once inside
    ``_blocker_flow`` for the flow factor. Two cycles there do not merely make
    the product wrong, they can name the wrong constraint on the one panel whose
    job is naming the constraint. Counted rather than argued: the handler must
    take one capture and pass it down.
    """
    class CountingState(DashboardState):
        reads = 0

        @property                       # type: ignore[misc]
        def snapshot(self):
            type(self).reads += 1
            return self._snap

        @snapshot.setter
        def snapshot(self, value):
            self._snap = value

    st = CountingState(config={"capital": 5000.0, "max_position_fraction": 0.25,
                               "max_cost_per_contract": 150})
    st.snapshot = snapshot
    st.record_cycle(_cycle(chain_contracts=len(snapshot.quotes)))
    client = TestClient(create_app(st))

    CountingState.reads = 0
    body = client.get("/api/blockers").json()
    assert body["binding_factor"]
    # One capture for the request. Two would be two cycles.
    assert CountingState.reads == 1, (
        f"/api/blockers read state.snapshot {CountingState.reads} times")


def test_the_dashboard_cannot_mutate_the_trading_loops_marks(snapshot):
    """Read-only is house rule 7, and it has to survive a careless handler.

    The marks dict a view carries is the engine's own object. A panel that could
    write to it would be a second path into the decision, and this one is
    reachable from a public tunnel.
    """
    st = DashboardState(snapshot=snapshot, marks={HELD: 3.52})
    view = st.view
    with pytest.raises(TypeError):
        view.marks[HELD] = 99.0          # type: ignore[index]
    with pytest.raises(dataclasses.FrozenInstanceError):
        view.snapshot = None             # type: ignore[misc]
    assert st.marks[HELD] == 3.52


def test_publish_cycle_binds_the_view_after_every_part_of_the_cycle(snapshot):
    """The writer half: one publish, and the view is the barrier.

    It has no caller yet -- ``app.py`` belongs to another owner -- so this is
    what the one-line edit named in ``publish_cycle``'s docstring will buy.
    """
    st = DashboardState()
    result = _cycle(chain_contracts=len(snapshot.quotes), clusters=0)
    view = st.publish_cycle(result, marks={HELD: 3.52}, snapshot=snapshot,
                            clusters=[])
    assert view.published is True
    assert view.parts_agree is True
    assert st.view is view, "a published view must be served, not re-captured"
    # And the individual attributes still hold exactly what they always did, so
    # nothing that reads them directly is broken by the migration.
    assert st.snapshot is snapshot
    assert st.marks == {HELD: 3.52}
    assert st.cycles[-1] is result


def test_a_view_left_behind_by_a_later_rebind_is_not_served(snapshot):
    """Half a migration is the same tear wearing a certificate.

    A publisher that sets the view and then rebinds one of the parts behind its
    back has left the view describing a cycle that no longer exists. The reader
    falls back to capturing rather than serving it, which is what makes it safe
    to merge this before the writer changes.
    """
    st = DashboardState()
    st.publish_cycle(_cycle(chain_contracts=len(snapshot.quotes)),
                     marks={}, snapshot=snapshot, clusters=[])
    st.snapshot = None                   # the four-rebind writer, still running
    view = st.view
    assert view.published is False
    assert view.snapshot is None


def test_status_says_whether_the_page_is_one_cycle(snapshot):
    """Stale data is always visibly stale, and a torn read is the same lie."""
    st = DashboardState(snapshot=snapshot)
    st.record_cycle(_cycle(chain_contracts=len(snapshot.quotes) + 1))
    body = TestClient(create_app(st)).get("/api/status").json()
    assert body["view"]["parts_agree"] is False
    assert body["view"]["disagreement"]
    assert body["view"]["cycle_at"]


def test_the_page_shows_a_torn_view_as_torn():
    """A field served and rendered nowhere is a field nobody finds out about."""
    src = INDEX.read_text(encoding="utf-8")
    assert 'id="c-view"' in src
    assert "function renderViewChip(" in src
    assert "renderViewChip(st.view)" in src
    fn = re.search(r"function renderViewChip\(.*?\n\}", src, re.S).group(0)
    assert "parts_agree" in fn and "snapshot_is_current" in fn


def test_the_page_never_prints_the_cost_floor_under_the_target_heading():
    """The column said "Target" and held ten times the spread."""
    src = INDEX.read_text(encoding="utf-8")
    assert "target_price" in src and "cost_floor_price" in src
    assert "Exit trigger:" in src
    assert "Target basis: " not in src, \
        "the old single-number caption is back"


PER_CYCLE = {"cycles", "snapshot", "clusters", "marks", "marks_detail", "marks_detail_at",
             "signals", "signals_at", "signals_threshold", "signals_cap",
             "quote", "regime", "intraday"}


def test_no_handler_reads_a_per_cycle_field_directly_off_the_state():
    """Every route reads the cycle through ``state.view``, once.

    This is the rule the two tests above only sample. A new handler that reaches
    for ``state.snapshot`` reopens the window by itself, and it will look
    perfectly correct in review -- every one of the ~33 sites this replaced did.
    ``_capture_view`` is the single permitted reader and is exempt.
    """
    tree = ast.parse(API.read_text(encoding="utf-8"))
    create = next(n for n in ast.walk(tree)
                  if isinstance(n, ast.FunctionDef) and n.name == "create_app")
    bad = []
    for node in ast.walk(create):
        if (isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "state"
                and node.attr in PER_CYCLE):
            bad.append(f"line {node.lineno}: state.{node.attr}")
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name) and node.func.id == "getattr"
                and len(node.args) >= 2
                and isinstance(node.args[0], ast.Name) and node.args[0].id == "state"
                and isinstance(node.args[1], ast.Constant)
                and node.args[1].value in PER_CYCLE):
            bad.append(f"line {node.lineno}: getattr(state, {node.args[1].value!r})")
    assert not bad, ("handlers must read the cycle through state.view: "
                     + "; ".join(bad))


def test_capturing_a_view_costs_no_sleep():
    """A dashboard read must never wait.

    A ``Crawl-delay`` honoured with ``time.sleep`` once stopped this bot's whole
    trading loop for ten minutes, and the API shares its process. The reader
    re-reads a torn state, at most twice, and never blocks.
    """
    src = API.read_text(encoding="utf-8")
    fn = re.search(r"def _capture_view\(.*?\n(?=\S)", src, re.S).group(0)
    assert "sleep(" not in fn
    st = DashboardState()
    assert _capture_view(st, reads=2).reads == 1


def test_an_empty_state_has_a_view_and_does_not_raise():
    """A process that has not run a cycle is the normal first thirty seconds."""
    view = DashboardState().view
    assert view.cycle is None
    assert view.parts_agree is True
    assert view.marks == {}
    assert view.as_json()["cycle_at"] is None
    assert isinstance(view, CycleView)


def test_the_freshness_panel_lists_only_what_the_book_holds():
    """It was serialising the whole chain on every five-second poll.

    `shift_marks` returns a Mark for every quote with a mid, so `/api/freshness`
    rendered **4,659 rows on a flat account** -- the operator saw a page that
    would not stop scrolling, and the one line the panel exists to show was
    buried under the entire option chain. The correction is only applied to held
    contracts, so those are the only rows whose basis can differ from the book.
    """

    from fastapi.testclient import TestClient

    from tbot.compute.freshmark import Mark
    from tbot.risk.portfolio import Portfolio
    from tbot.web.api import DashboardState, create_app

    state = DashboardState()

    class Snap:
        spot = 368.0
        underlying_last = 371.0
        data_age_s = 900.0
        age_is_measured = False
        underlying_realtime = True

    state.snapshot = Snap()
    pf = Portfolio(starting_cash=5000.0)
    state.portfolio = pf
    # Two thousand quotes in the chain; none of them held.
    state.marks_detail = {
        f"TSLA260918C{i:08d}": Mark(value=1.0, basis="recorded",
                                    effective_age_s=900.0, recorded=1.0)
        for i in range(2000)
    }
    body = TestClient(create_app(state)).get("/api/freshness").json()
    assert body["marks"] == [], (
        f"a flat account rendered {len(body['marks'])} rows; it must render 0")


@pytest.mark.usefixtures("offline_world")
def test_the_cycle_is_published_in_one_act_by_a_real_run():
    """`publish_cycle` had no caller, which is the whole defect.

    The reader half merged first, on purpose and documented as such: with the
    four-rebind writer still in place `_view` stayed `None` for the life of
    every process and every request fell through to `_capture_view`. A writer
    nobody calls is not a fix -- it is a fix-shaped object, and `docs/gaps.md`
    listed this one under "built but never called" while the torn reads it
    closes went on happening.

    The window is milliseconds wide because `self.engine.marks()` runs inside
    it. Measured against the four-rebind writer with 1 ms of work in the gap:
    **35.17% of reads torn, 35.16% served that way.** With one publish, 0.01%
    and 0.00%.

    So this asserts the CALL PATH, not the function: a real `run_once` against
    a real `Application` must leave a published view behind. A test of
    `publish_cycle` in isolation passes whether or not anything calls it, and
    that is exactly how this shipped unwired.
    """
    import datetime as dt
    import tempfile

    from tbot.app import build
    from tbot.market_calendar import ET

    at = dt.datetime(2026, 9, 8, 15, 0, tzinfo=ET)     # a Tuesday, mid-session
    app = build({"TBOT_DATA_DIR": tempfile.mkdtemp()})
    try:
        app.run_once(at)
        view = app.dashboard._view
    finally:
        app.close()

    assert view is not None, (
        "a real cycle left no published view; publish_cycle has no caller "
        "again and every dashboard read is back on the torn fallback")
    assert view.cycle is not None or view.marks is not None
    # The identity check the reader relies on: what was published is exactly
    # what the cycle held, not an equal-looking copy from another one.
    assert app.dashboard._view_parts, "nothing recorded what was published"
