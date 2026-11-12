"""The post-mortem writer was built, tested and called by nobody (PM-2).

PM-1 shipped ``settle_postmortems`` with passing tests and no caller, which this
repository has paid for five times in one day (``refresh_rates``, ``venue_status``,
restored learning, ``reconcile()``'s return value, GEX provenance). PM-2 is the
call: ``Application._settle_postmortems``, from ``run_once``, after
``_record_history`` and before ``_record_observability``.

The four things CLAUDE.md asks to be named before a feature is finished, each
guarded below by a test named after the way it goes wrong:

* **the writer, and the cycle it runs on**: ``settle_postmortems``, from
  ``_settle_postmortems``, from ``run_once``, every cycle, behind a gate, two
  trips at most (``test_the_cycle_never_called_the_postmortem_stage``);
* **the reader, and where it is visible**: ``/api/trades`` -> ``renderTrades``
  (``test_the_postmortem_was_served_and_never_drawn.py``);
* **across a restart**: the rows are in the ledger and an unsettled trip is
  found by its key (``test_a_restart_lost_the_postmortems_or_wrote_them_twice``);
* **which venue**: the row carries ``venue`` and ``book_source`` and only Webull
  is explained (``test_the_postmortem_forgot_which_venue_it_was_explaining``).

Every cycle here is the real ``run_once``.
"""
import ast
import datetime as dt
import pathlib
import sys
import time

import pytest

from tbot import app as app_mod
from tbot.config import DEFAULTS, load_config
from tbot.storage import postmortem as store
from tbot.storage.postmortem import RETRY_AFTER_S
from tbot.storage.trades import rebuild_portfolio
from tests.postmortem_wiring_support import (
    AFTER,
    book,
    book_behind,
    make_app,
    other_contract,
    rows,
    second_trip_on_the_same_contract,
    trade_one,
)

SRC = pathlib.Path(app_mod.__file__).parent


@pytest.fixture()
def app(tmp_path):
    a = make_app(tmp_path)
    yield a
    a.close()


@pytest.fixture()
def spy(monkeypatch):
    """The real writer, counted."""
    real = app_mod.settle_postmortems
    calls: list[dict] = []

    def counted(conn, **kw):
        out = real(conn, **kw)
        calls.append({"at": kw.get("now"), "max_trips": kw.get("max_trips"), "out": out})
        return out

    monkeypatch.setattr(app_mod, "settle_postmortems", counted)
    return calls


def _methods():
    tree = ast.parse((SRC / "app.py").read_text())
    cls = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "Application")
    return {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}


# ------------------------------------------------------------ the call path
def test_the_cycle_never_called_the_postmortem_stage(app, tmp_path):
    """Tests prove a component works; they do not prove anyone calls it.

    Two halves. The call path is written down (``run_once`` -> ``_settle_postmortems``
    -> ``settle_postmortems``, after the history write and the tick, before the
    observability writes) and it RUNS: a real ``run_once`` on a ledger with a closed
    Webull trade and its recorded book leaves a row.
    """
    methods = _methods()
    called = {n.func.attr if isinstance(n.func, ast.Attribute) else n.func.id
              for n in ast.walk(methods["_settle_postmortems"]) if isinstance(n, ast.Call)
              and isinstance(n.func, ast.Attribute | ast.Name)}
    assert "settle_postmortems" in called, "the stage no longer calls the writer"
    lines: dict[str, int] = {}
    for node in ast.walk(methods["run_once"]):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            lines.setdefault(node.func.attr, node.lineno)
    assert "_settle_postmortems" in lines, (
        "run_once does not call the post-mortem stage: the writer is built, tested and never called")
    assert lines["tick"] < lines["_record_history"] < lines["_settle_postmortems"] < lines[
        "_record_observability"], "the stage left its place between the history write and the observability writes"

    trade_one(app.conn)
    book(tmp_path / "pq")
    app.run_once(AFTER)

    (row,) = rows(app.conn)
    assert row["status"] == "complete" and row["venue"] == "webull"
    assert row["book_source"] == "webull_chain"


def _postmortem_calls(run):
    """Every function in the two post-mortem modules that ``run()`` enters, by name.

    ``sys.setprofile`` sees the real call path, whatever it is spelled as: a direct
    call, a lazy import inside a function, a call through a helper. A text scan of one
    file or a monkeypatch of one name sees only the spelling the author thought of.
    """
    from tbot.learning import postmortem as pure
    watched = {pathlib.Path(store.__file__).resolve(), pathlib.Path(pure.__file__).resolve()}
    entered: list[str] = []

    def watch(frame, event, arg):
        if event == "call" and pathlib.Path(frame.f_code.co_filename).resolve() in watched:
            entered.append(frame.f_code.co_name)

    sys.setprofile(watch)
    try:
        run()
    finally:
        sys.setprofile(None)
    return entered


def test_replay_ran_the_postmortem(app, tmp_path):
    """Replay is pure: rebuilding state from the event log re-submits no order, calls
    no model, and neither reads nor writes the post-mortem.

    Measured on the real call path (``rebuild_portfolio`` on a ledger holding a closed
    trade and its recorded book), not by scanning one file for a word.
    """
    trade_one(app.conn)
    book(tmp_path / "pq")
    statements: list[str] = []
    app.conn.set_trace_callback(statements.append)
    try:
        entered = _postmortem_calls(lambda: rebuild_portfolio(app.conn, 1000.0))
    finally:
        app.conn.set_trace_callback(None)

    assert entered == [], f"replay entered the post-mortem: {entered}"
    assert [s for s in statements if "trade_postmortem" in s] == [], "replay touched its table"
    assert rows(app.conn) == []


def test_a_restart_replayed_through_the_postmortem(tmp_path):
    """The other replay: a process that starts on a ledger already holding closed
    trades and their book. Booting rebuilds the portfolio from the event log; it must
    not enter the post-mortem or leave a row (the stage belongs to the cycle)."""
    first = make_app(tmp_path)
    try:
        trade_one(first.conn)
        book(tmp_path / "pq")
    finally:
        first.close()

    built: list = []
    entered = _postmortem_calls(lambda: built.append(make_app(tmp_path)))
    (again,) = built
    try:
        assert entered == [], f"boot entered the post-mortem: {entered}"
        assert rows(again.conn) == []
    finally:
        again.close()


# ------------------------------------------------------------ never raises
def test_a_failing_postmortem_stage_raised_into_the_cycle(app, monkeypatch, caplog):
    """A cycle never raises. A stage that fails is recorded and the loop continues."""
    def boom(*a, **k):
        raise RuntimeError("the book fell over")

    monkeypatch.setattr(app_mod, "settle_postmortems", boom)
    trade_one(app.conn)
    book(pathlib.Path(app.config["parquet_dir"]))

    with caplog.at_level("ERROR"):
        result = app.run_once(AFTER)            # must not raise

    assert result is not None
    assert any("post-mortem failed" in r.getMessage() for r in caplog.records), (
        "the failure was swallowed without a trace")

    # And the guard sits in run_once itself, so a stage that dies BEFORE its own
    # code (an attribute missing on a hand-built Application) is still contained.
    monkeypatch.setattr(app, "_settle_postmortems",
                        lambda *a, **k: (_ for _ in ()).throw(AttributeError("no such thing")))
    assert app.run_once(AFTER + dt.timedelta(minutes=1)) is not None


def test_an_unreadable_ledger_raised_out_of_the_gate(app, monkeypatch):
    """The gate reads the ledger before the writer does. A failing read is logged and
    the cycle goes on; the writer is not asked on a ledger that cannot answer."""
    class Dead:
        def execute(self, *a, **k):
            raise RuntimeError("database disk image is malformed")

    monkeypatch.setattr(app, "conn", Dead())
    app._settle_postmortems(AFTER)                # must not raise


# ------------------------------------------------------------ the guards
def test_a_reporting_process_wrote_the_postmortem_table(app, tmp_path):
    """``--status`` and ``--lab`` run beside the live service and hold no instance
    lock. They write nothing the service owns."""
    trade_one(app.conn)
    book(tmp_path / "pq")
    app.read_only = True

    app.run_once(AFTER)

    assert rows(app.conn) == []


def test_the_postmortem_stage_ran_with_its_switch_off(app, tmp_path, spy):
    """A component that cannot be turned off is one whose cost cannot be measured.
    With the switch off the stage does not touch the ledger at all."""
    trade_one(app.conn)
    book(tmp_path / "pq")
    app.config["trade_postmortem_enabled"] = False

    app.run_once(AFTER)
    app.run_once(AFTER + dt.timedelta(minutes=1))

    assert spy == [], "the writer was asked with the switch off"
    assert rows(app.conn) == []

    class Untouchable:
        def execute(self, *a, **k):
            raise AssertionError("the stage read the ledger with its switch off")

    app.conn = Untouchable()
    app._settle_postmortems(AFTER)                # returns before any read


def test_the_switch_the_stage_reads_is_declared_to_the_operator():
    """A key read but not declared cannot be set. A NEW key, because a settings
    row outranks a changed default (the R17D-A lesson); on by default."""
    assert DEFAULTS["trade_postmortem_enabled"] is True
    assert load_config(env={})["trade_postmortem_enabled"] is True
    assert load_config(env={"TBOT_TRADE_POSTMORTEM_ENABLED": "false"})[
        "trade_postmortem_enabled"] is False
    assert "trade_postmortem_enabled" in (SRC / "app.py").read_text()


def test_the_stage_ran_with_the_switch_flipped_back_on(app, tmp_path, spy):
    """Flipping it off and on again resumes where it stopped: rows are written once."""
    trade_one(app.conn)
    book(tmp_path / "pq")
    app.config["trade_postmortem_enabled"] = False
    app.run_once(AFTER)
    assert rows(app.conn) == []
    app.config["trade_postmortem_enabled"] = True
    app.run_once(AFTER + dt.timedelta(minutes=1))
    assert len(rows(app.conn)) == 1


# ------------------------------------------------------------ the gate
def test_a_quiet_minute_read_the_book_anyway(app, tmp_path, spy):
    """A cycle with no new fill and nothing waiting costs one indexed read and
    stops. Asked every minute, the stage would parse a parquet file 390 times a
    session to learn nothing."""
    trade_one(app.conn)
    book(tmp_path / "pq")

    app.run_once(AFTER)
    assert len(spy) == 1 and spy[0]["out"].inserted == 1
    for minute in (1, 2, 3):
        app.run_once(AFTER + dt.timedelta(minutes=minute))
    assert len(spy) == 1, f"the writer was asked on {len(spy) - 1} quiet minute(s)"

    second_trip_on_the_same_contract(app.conn)          # a new fill: the gate opens
    app.run_once(AFTER + dt.timedelta(minutes=4))
    assert len(spy) == 2


def test_the_first_cycle_after_a_start_did_not_catch_up(app, spy):
    """It runs once on the first cycle after a start even when no fill has changed:
    that is the catch-up that explains the days it was not alive for."""
    app.run_once(AFTER)
    app.run_once(AFTER + dt.timedelta(minutes=1))
    assert len(spy) == 1


def test_the_catch_up_explained_nothing_it_had_not_been_shown(app, tmp_path, spy):
    """A start on a ledger that already holds trades settles them on the first
    cycle, including the ones the previous process never reached."""
    trade_one(app.conn)
    book(tmp_path / "pq")
    app.run_once(AFTER)
    assert [r["status"] for r in rows(app.conn)] == ["complete"]


def test_a_trip_waiting_on_the_book_was_asked_again_every_minute(app, tmp_path, spy):
    """A trip the book has not caught up with is waiting, not unexplainable. It is
    asked again when its retry time has come, not every minute and not never."""
    trade_one(app.conn)
    book_behind(tmp_path / "pq")
    same_day = dt.datetime(2026, 9, 28, 15, 48, tzinfo=dt.UTC)      # 11:48 ET, one minute after the exit

    app.run_once(same_day)
    assert len(spy) == 1 and spy[0]["out"].waiting == 1 and rows(app.conn) == []
    app.run_once(same_day + dt.timedelta(minutes=1))
    app.run_once(same_day + dt.timedelta(seconds=RETRY_AFTER_S - 1))
    assert len(spy) == 1, "the waiting trip was asked again before its retry time"

    book(tmp_path / "pq")                      # the next snapshot arrives
    app.run_once(same_day + dt.timedelta(seconds=RETRY_AFTER_S + 1))
    assert len(spy) == 2
    assert [r["status"] for r in rows(app.conn)] == ["complete"]


def test_a_finished_ledger_was_asked_again_every_five_minutes(app, tmp_path, spy):
    """Every trip explained is a finished job: no retry timer. (The stage tells
    "nothing left" from "could not look" by the reason the writer gives, and a
    reworded reason would turn this into a read every five minutes.)"""
    for i in range(2):
        trade_one(app.conn, suffix=str(i), occ=other_contract(i))
    book(tmp_path / "pq")
    app.run_once(AFTER)                               # two written: the cap, so ask again at once
    assert len(spy) == 1 and spy[0]["out"].inserted == 2
    app.run_once(AFTER + dt.timedelta(minutes=1))     # nothing left to explain
    assert len(spy) == 2 and "already has" in spy[1]["out"].reason
    assert app._postmortem_retry_at is None
    app.run_once(AFTER + dt.timedelta(seconds=RETRY_AFTER_S * 3))
    assert len(spy) == 2, "a finished ledger was read again on a timer"


def test_a_missing_book_was_written_off_instead_of_retried_after_the_interval(app, spy):
    """No recorded book on this disk is not a verdict on the trade: the stage looks
    again after the retry interval (the directory may be mounted later) -- not every
    minute, and not never."""
    trade_one(app.conn)                                  # and no book directory at all
    app.run_once(AFTER)
    assert len(spy) == 1 and spy[0]["out"].reason
    assert app._postmortem_retry_at == AFTER + dt.timedelta(seconds=RETRY_AFTER_S)
    app.run_once(AFTER + dt.timedelta(seconds=RETRY_AFTER_S - 1))
    assert len(spy) == 1, "the missing book was asked about again before its retry time"
    app.run_once(AFTER + dt.timedelta(seconds=RETRY_AFTER_S + 1))
    assert len(spy) == 2


def test_a_trip_that_failed_to_explain_was_never_asked_again(app, tmp_path, spy, monkeypatch):
    """The other retry path: the writer ran, one trip raised, and it reports an error
    count and NO reason (the run did something). That is not a finished ledger and not
    a trip waiting on the book; nothing but the error count says "look again", so the
    stage must read it -- otherwise a trip that failed once is left unexplained until a
    new fill happens to open the gate."""
    trade_one(app.conn)
    book(tmp_path / "pq")
    real = store._answer

    def broken(*a, **k):
        raise RuntimeError("the parquet part was half written")

    monkeypatch.setattr(store, "_answer", broken)
    app.run_once(AFTER)
    out = spy[0]["out"]
    assert out.errors == 1 and out.reason is None and out.retry_at is None, out
    assert rows(app.conn) == []
    assert app._postmortem_retry_at == AFTER + dt.timedelta(seconds=RETRY_AFTER_S)

    app.run_once(AFTER + dt.timedelta(seconds=RETRY_AFTER_S - 1))
    assert len(spy) == 1, "a failed trip was asked about every minute"

    monkeypatch.setattr(store, "_answer", real)          # the part is whole again
    app.run_once(AFTER + dt.timedelta(seconds=RETRY_AFTER_S + 1))
    assert len(spy) == 2 and [r["status"] for r in rows(app.conn)] == ["complete"]


# ------------------------------------------------------------ the cost
def test_the_postmortem_stage_blocked_the_trading_loop(app, tmp_path, spy):
    """At most two trips a cycle, and a backlog still clears.

    Five closed trips. One cycle writes two (the loop does not wait on more).
    Nothing new fills, yet the next cycles go on, because the cap and not the work
    stopped the run -- otherwise a backlog of forty would stall at two.
    """
    for i in range(5):
        trade_one(app.conn, suffix=str(i), occ=other_contract(i))
    book(tmp_path / "pq")

    app.run_once(AFTER)
    assert all(c["max_trips"] == app_mod.POSTMORTEM_MAX_TRIPS_PER_CYCLE == 2 for c in spy)
    assert len(rows(app.conn)) == 2, "one cycle wrote more than the cap"
    app.run_once(AFTER + dt.timedelta(minutes=1))
    assert len(rows(app.conn)) == 4
    app.run_once(AFTER + dt.timedelta(minutes=2))
    assert len(rows(app.conn)) == 5, "the backlog stalled at the cap"
    app.run_once(AFTER + dt.timedelta(minutes=3))
    assert len(rows(app.conn)) == 5


class SkewedTime:
    """``app.py``'s view of the ``time`` module, with a monotonic clock the test can push.

    Only the application module sees it (the real module is untouched), so a breaker or
    a lock elsewhere keeps its honest clock.
    """

    def __init__(self):
        self.skew = 0.0

    def monotonic(self):
        return time.monotonic() + self.skew

    def __getattr__(self, name):
        return getattr(time, name)


def _slow_history(app, monkeypatch, clock, *, seconds):
    """Make ``_record_history`` (the stage just before the post-mortem) take ``seconds``
    of the cycle on the first cycle only. The real ``run_once`` takes the stopwatch."""
    real = app._record_history
    spent = {"once": False}

    def slow(*a, **k):
        out = real(*a, **k)
        if not spent["once"]:
            spent["once"] = True
            clock.skew += seconds
        return out

    monkeypatch.setattr(app, "_record_history", slow)


def test_a_late_cycle_was_made_later_by_the_postmortem(app, tmp_path, spy, monkeypatch):
    """A cycle that has already used its cadence does not get a parquet read added to
    it. Driven through the REAL ``run_once``: it is ``run_once`` that takes the
    stopwatch and passes it, and a stage tested only by calling it with a hand-made
    stopwatch passes just as well when ``run_once`` never passes one.

    The slow part is an earlier stage (the history write) that takes 61 of the 60
    seconds. The gate is left where it was, so the next cycle asks."""
    trade_one(app.conn)
    book(tmp_path / "pq")
    app.config["cycle_seconds"] = 60.0
    clock = SkewedTime()
    monkeypatch.setattr(app_mod, "time", clock)
    _slow_history(app, monkeypatch, clock, seconds=61.0)

    app.run_once(AFTER)
    assert spy == [], "the post-mortem was added to a cycle that had already overrun"
    assert rows(app.conn) == []
    assert app._postmortem_ran is False, "a skipped cycle closed the gate"

    app.run_once(AFTER + dt.timedelta(minutes=1))        # an on-time cycle
    assert len(spy) == 1 and len(rows(app.conn)) == 1


def test_a_slow_but_on_time_cycle_lost_its_postmortem(app, tmp_path, spy, monkeypatch):
    """The skip is for a cycle that has used ALL of its seconds, not one that is merely
    slow: 30 of 60 still gets the stage."""
    trade_one(app.conn)
    book(tmp_path / "pq")
    app.config["cycle_seconds"] = 60.0
    clock = SkewedTime()
    monkeypatch.setattr(app_mod, "time", clock)
    _slow_history(app, monkeypatch, clock, seconds=30.0)

    app.run_once(AFTER)

    assert len(spy) == 1 and len(rows(app.conn)) == 1


# ------------------------------------------------------------ the four things
def test_a_restart_lost_the_postmortems_or_wrote_them_twice(tmp_path):
    """Across a restart: the rows are in the ledger and an unsettled trip is found by
    its key. The only thing lost is the retry timer."""
    first = make_app(tmp_path)
    try:
        trade_one(first.conn)
        book(tmp_path / "pq")
        first.run_once(AFTER)
        (before,) = rows(first.conn)
        second_trip_on_the_same_contract(first.conn)     # closed, not yet explained
    finally:
        first.close()

    again = make_app(tmp_path)                            # the restart: same disk, new process
    try:
        assert again._postmortem_ran is False and again._postmortem_retry_at is None
        again.run_once(AFTER + dt.timedelta(minutes=5))
        after = rows(again.conn)
    finally:
        again.close()

    assert after[0] == before, "the restart rewrote a row it had already written"
    assert len(after) == 2, "the trip closed while the process was down was not settled"
    assert len({r["trip_key"] for r in after}) == 2


def test_the_postmortem_forgot_which_venue_it_was_explaining(app, tmp_path):
    """Per venue: the row says which venue and which book explained it, and only the
    venue with a recorded book of its own is explained."""
    trade_one(app.conn)                                   # webull
    trade_one(app.conn, venue="simulator", suffix="s", occ=other_contract(1))   # a simulated trip
    book(tmp_path / "pq")

    app.run_once(AFTER)
    app.run_once(AFTER + dt.timedelta(minutes=1))
    by_key = {r["trip_key"]: r for r in rows(app.conn)}

    webull = next(r for k, r in by_key.items() if "webull-e1" in k)
    sim = next(r for k, r in by_key.items() if "simulator-es" in k)
    assert (webull["venue"], webull["book_source"], webull["status"]) == (
        "webull", "webull_chain", "complete")
    assert sim["status"] == "unavailable" and sim["book_source"] is None
    assert sim["venue"] == "simulator"


def test_nothing_that_trades_can_reach_the_stage():
    """Display only. The stage lives in ``app.py``, outside the decision path, and no
    module of the decision path imports it or reads its table."""
    for path in SRC.rglob("*.py"):
        rel = str(path.relative_to(SRC))
        if not rel.startswith(("engine.py", "risk", "paper_trading/risk", "compute", "shadow_learning/compute", "paper_trading/compute", "agents", "broker", "data",
                               "learning/loop.py")):
            continue
        text = path.read_text()
        assert "trade_postmortem" not in text and "settle_postmortems" not in text, rel
