"""The capability ladder decided every cycle and kept no reason (IS-2).

Measured on the four Webull sessions 28 Sep - 1 Oct 2026: the ladder sat at L3
for 73.5% of in-session cycles (1,142 of 1,554) and nobody could say why. The
reason string is computed by ``CapabilityLadder._target`` on every cycle and
thrown away unless the *held level* moves, ``ladder.history`` dies with the
process, and ``capability_event`` -- in the schema since the first commit --
had 0 rows and no writer.

Every test is named after the mistake it stops coming back. The record is
**display-only**: the switch ``capability_events_enabled`` ships ON under the
ship-ON policy (it records and displays, it can never change what the bot
buys, sells or sizes) and the tests below pin the part that makes that safe,
that the loop is otherwise identical with it on and off.
"""
from __future__ import annotations

import ast
import datetime as dt
import inspect
import pathlib
import random
import sqlite3
from types import SimpleNamespace

import pytest

from tbot import app as app_mod
from tbot.config import DEFAULTS, load_config
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, Level, SourceRegistry
from tbot.storage.db import connect, migrate
from tbot.storage.health_log import capability_events, record_capability_event

# 10:00 ET on a normal Friday: the market is open.
NOW = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)
MINUTE = dt.timedelta(minutes=1)
SRC = pathlib.Path(app_mod.__file__).parent


@pytest.fixture()
def db(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _rows(db):
    return [tuple(r) for r in db.execute(
        "SELECT at, level, reason FROM capability_event ORDER BY event_id")]


# ------------------------------------------------------------------ fixtures
class Desk:
    """A ladder over a small registry, stepped one minute at a time."""

    def __init__(self, start=NOW):
        self.reg = SourceRegistry()
        self.reg.register("webull_chain", critical=True, expected_gap_s=300.0)
        self.reg.register("pr_newswire", expected_gap_s=1800.0)
        self.reg.register("google_news", expected_gap_s=1800.0)
        self.ladder = CapabilityLadder(self.reg)
        self.now = start
        for name in self.reg.sources:
            self.reg.get(name).record_success(self.now, content_ts=self.now)

    def step(self, *, down=(), market_open=True, venue_halt=None):
        """One minute: sources in ``down`` fail, the rest answer, then evaluate."""
        self.now += MINUTE
        for name, health in self.reg.sources.items():
            if name in down:
                health.record_failure(self.now, "HTTP 404")
            else:
                health.record_success(self.now, content_ts=self.now)
        self.ladder.evaluate(self.now, market_open=market_open,
                             venue_halt=venue_halt)
        return self.now


def _app(db, ladder, **config):
    """The least Application that ``_record_capability`` needs.

    ``Application.__new__`` on purpose: the status tests build the same bare
    object, and the writer must work on it (``getattr`` for its own state).
    """
    app = app_mod.Application.__new__(app_mod.Application)
    app.config = {**DEFAULTS, **config}
    app.conn = db
    app.engine = SimpleNamespace(ladder=ladder)
    return app


# ------------------------------------------------------- the writer existed
def test_capability_event_had_no_writer_and_stayed_empty(db):
    """The defect: the table existed from the first commit with 0 rows."""
    assert _rows(db) == []
    desk = Desk()
    now = desk.step(market_open=False)
    app = _app(db, desk.ladder)

    app._record_capability(now)

    rows = _rows(db)
    assert len(rows) == 1
    at, level, reason = rows[0]
    assert dt.datetime.fromisoformat(at) == now
    assert level == "L0"
    assert reason == "process start; market closed"


def test_a_level_that_held_for_an_hour_is_one_row_not_sixty(db):
    """Writing every cycle is the 31,200-writes-a-day mistake health_log documents."""
    desk = Desk()
    app = _app(db, desk.ladder)
    for _ in range(60):
        now = desk.step()
        app._record_capability(now)

    rows = _rows(db)
    # L0 held while the first reading is confirmed, then L4 once: two rows for
    # an hour, and never one per cycle.
    assert [r[1] for r in rows] == ["L0", "L4"]
    assert len(rows) == 2


def test_a_changed_binding_set_inside_one_level_is_recorded_not_left_stale(db):
    """`history[-1]` names a cause that no longer holds (88% of cycles on 28 Sep).

    The held level stays L3 while the set of sources holding it shrinks. A row
    keyed on the level alone would keep saying `pr_newswire, google_news`.
    """
    desk = Desk()
    app = _app(db, desk.ladder)
    for _ in range(3):                                 # earn L4 first
        app._record_capability(desk.step())
    app._record_capability(desk.step(down=("pr_newswire", "google_news")))
    assert desk.ladder.level is Level.L3_REDUCED
    app._record_capability(desk.step(down=("pr_newswire",)))
    assert desk.ladder.level is Level.L3_REDUCED       # the level did not move

    reasons = [r[2] for r in _rows(db) if r[1] == "L3"]
    assert reasons == ["impaired: google_news, pr_newswire",
                       "impaired: pr_newswire"]


def test_an_upgrade_being_confirmed_is_recorded_as_held_below_its_target(db):
    """A row reading "L0, all observed sources healthy" is a contradiction.

    The ladder holds L0 until the second reading asks for the higher rung. The
    row must say it is held, and by how much of the confirmation it has.
    """
    desk = Desk()
    app = _app(db, desk.ladder)
    app._record_capability(desk.step())                # first reading
    assert desk.ladder.level is Level.L0_HALTED
    app._record_capability(desk.step())                # second: confirmed

    rows = _rows(db)
    assert rows[0][1] == "L0"
    assert rows[0][2] == ("process start; all observed sources healthy; held "
                          "at L0 until L4 is confirmed (1 of 2)")
    assert rows[1][1] == "L4"
    assert rows[1][2] == "all observed sources healthy"


def test_a_restart_is_recorded_as_a_drop_to_l0_and_not_as_silence(db):
    """22 Sep 09:47, 1 Oct 10:55 and 11:07: a restart looks like a halt.

    The stored rows survive the process; the new process's first call must
    always write, even though its (level, target, reason) equals what the old
    process last wrote.
    """
    first = Desk()
    app = _app(db, first.ladder)
    for _ in range(4):
        app._record_capability(first.step())
    assert _rows(db)[-1][1] == "L4"

    second = Desk(start=first.now)                     # a new process, fresh ladder
    reborn = _app(db, second.ladder)
    reborn._record_capability(second.step())

    rows = _rows(db)
    assert len(rows) == 3
    assert rows[-1][1] == "L0"
    assert rows[-1][2].startswith("process start; ")


def test_replaying_one_cycle_does_not_duplicate_a_level_event(db):
    """Idempotent on (at, level): a retried cycle or a second process."""
    assert record_capability_event(db, NOW, "L3", "impaired: pr_newswire") is True
    # The row is already there. That is success, not failure, so the caller's
    # key is not left stale by a retry.
    assert record_capability_event(db, NOW, "L3", "impaired: pr_newswire") is True
    assert len(_rows(db)) == 1

    # The same instant at another level is a different fact.
    assert record_capability_event(db, NOW, "L2", "critical source down: x")
    assert len(_rows(db)) == 2

    # And two processes announcing the same cycle write it once.
    desk = Desk()
    now = desk.step(market_open=False)
    _app(db, desk.ladder)._record_capability(now)
    _app(db, desk.ladder)._record_capability(now)
    assert len(_rows(db)) == 3


def test_a_naive_level_timestamp_is_an_error_not_a_guess_at_utc(db):
    """Guessing a zone is how sessions end up an hour wrong."""
    naive = dt.datetime(2026, 9, 18, 14, 0)
    assert record_capability_event(db, naive, "L3", "x") is False
    assert _rows(db) == []


def test_the_level_writer_can_never_stop_a_cycle(db, tmp_path):
    """A cycle never raises: closed store, unmigrated store, absurd reason."""
    desk = Desk()
    now = desk.step()

    # A reason of 10,000 characters is stored truncated, not refused.
    assert record_capability_event(db, now, "L3", "x" * 10_000) is True
    assert len(_rows(db)[0][2]) == 400

    # A level the table's CHECK refuses is reported as a failure, not raised.
    assert record_capability_event(db, now, "L9", "bad") is False
    assert record_capability_event(db, now, None, "bad") is False

    # A closed connection.
    broken = connect(tmp_path / "broken.sqlite3")
    migrate(broken)
    broken.close()
    assert record_capability_event(broken, now, "L3", "x") is False
    assert capability_events(broken) == []
    app = _app(broken, desk.ladder)
    app._record_capability(now)                        # does not raise
    assert getattr(app, "_capability_key", None) is None, (
        "a write that failed must be retried, so the key stays unset")

    # A store that was never migrated is a missing table, not a crash.
    bare = sqlite3.connect(":memory:")
    assert record_capability_event(bare, now, "L3", "x") is False
    assert capability_events(bare) == []
    _app(bare, desk.ladder)._record_capability(now)
    bare.close()


def test_the_reader_returns_newest_first_with_aware_timestamps(db):
    record_capability_event(db, NOW, "L0", "first")
    record_capability_event(db, NOW + MINUTE, "L4", "second")
    events = capability_events(db, limit=10)
    assert [e["reason"] for e in events] == ["second", "first"]
    assert all(e["at"].tzinfo is not None for e in events)
    assert events[0]["at"] == NOW + MINUTE and events[0]["level"] == "L4"
    assert len(capability_events(db, limit=1)) == 1


def test_the_reader_orders_by_when_a_row_was_seen_not_by_its_timestamp_text(db):
    """`ORDER BY at` sorts ISO text, and text is not time.

    Two processes overlap in a blue-green restart and the newer process writes
    a row stamped EARLIER than one the older process wrote a moment before. The
    contract is the order the rows were seen in (rowid), which is also what
    "most recent change first" has to mean to a person. Sorting on ``at``
    would put the older-stamped row last and the status page would show a
    level that no longer holds as the current one.
    """
    record_capability_event(db, NOW + MINUTE, "L4", "seen first, stamped later")
    record_capability_event(db, NOW, "L3", "seen second, stamped earlier")
    events = capability_events(db, limit=10)
    assert [e["reason"] for e in events] == [
        "seen second, stamped earlier", "seen first, stamped later"]


# ---------------------------------------------------- the ladder is unmoved
def _script(seed: int, n: int = 200):
    """A deterministic flapping history: which sources fail, and the context."""
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        down = tuple(s for s in ("webull_chain", "pr_newswire", "google_news")
                     if rng.random() < 0.2)
        out.append(dict(
            down=down,
            market_open=rng.random() > 0.05,
            venue_halt="timeout" if rng.random() < 0.03 else None))
    return out


def test_reading_the_ladders_reason_does_not_move_the_ladder():
    """The accessor must never change a level in the money path.

    The same scripted cycles run twice, once with ``describe()`` (and the two
    attributes behind it) read after every evaluation and once never. Every
    level, every history row, and the confirmation counters must agree cycle by
    cycle.
    """
    for seed in range(5):
        plain, watched = Desk(), Desk()
        for step in _script(seed):
            plain.step(**step)
            watched.step(**step)
            watched.ladder.describe()
            _ = (watched.ladder.last_target, watched.ladder.last_reason)
            assert plain.ladder.level is watched.ladder.level
            assert (plain.ladder._pending, plain.ladder._pending_count) == (
                watched.ladder._pending, watched.ladder._pending_count)
        assert plain.ladder.history == watched.ladder.history
        assert len(plain.ladder.history) > 3, "the script never moved the ladder"


def test_describe_before_any_evaluation_says_so():
    ladder = Desk().ladder
    assert ladder.last_target is None
    assert ladder.describe() == "not evaluated yet"


def test_the_levels_are_identical_with_the_recorder_on_and_off(db):
    """Requirement zero: the recorded 28 Sep - 1 Oct events stay 1,553 of 1,554.

    Here the stepped script stands in for the log (the replay over the recorded
    sources is a separate live check); the property is the same: running the
    writer between cycles cannot move a level.
    """
    for seed in range(3):
        off, on = Desk(), Desk()
        app = _app(db, on.ladder)
        for step in _script(seed):
            off.step(**step)
            now = on.step(**step)
            app._record_capability(now)
            assert off.ladder.level is on.ladder.level
        assert off.ladder.history == on.ladder.history


def _quiet_app(tmp_path, **env):
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
                         **env})
    app.engine.fetch_chain = lambda now: None
    app.engine.fetch_news = lambda now: []
    app.engine.marks = lambda: {}
    app.engine.reconciled = True
    app.quote_reader = None
    app.spot_rotation = None
    if app.dashboard is not None:
        app.dashboard.regime_reader = None
    return app


def test_the_loop_is_identical_with_the_level_record_on_and_off(tmp_path):
    """A real ``run_once`` over several cycles, switch on against switch off.

    Same levels, same cycle summaries, same history. Only ``capability_event``
    differs, and only the ON run writes it.
    """
    runs = {}
    for label, flag in (("on", "true"), ("off", "false")):
        sub = tmp_path / label
        sub.mkdir()
        app = _quiet_app(sub, TBOT_CAPABILITY_EVENTS_ENABLED=flag)
        try:
            assert app.config["capability_events_enabled"] is (flag == "true")
            app.registry.get("webull_chain").record_success(NOW, content_ts=NOW)
            summaries = []
            for i in range(6):
                at = NOW + i * MINUTE
                app.registry.get("webull_chain").record_success(at, content_ts=at)
                result = app.run_once(at)
                summaries.append((str(app.engine.ladder.level), result.summary()))
            events = app.conn.execute(
                "SELECT COUNT(*) FROM capability_event").fetchone()[0]
            runs[label] = (summaries, list(app.engine.ladder.history), events)
        finally:
            app.close()
    assert runs["on"][0] == runs["off"][0]
    assert runs["on"][1] == runs["off"][1]
    assert runs["on"][2] >= 1 and runs["off"][2] == 0


# ------------------------------------------------------ the switch and scope
def test_the_capability_events_switch_ships_on_and_off_writes_nothing(db):
    """Ship-ON policy: it only records and displays, so it is a NEW key, ON.

    A settings row seeded from an older default outranks a changed default, so
    the key has to be one nobody has seen. The rollback is one line.
    """
    assert DEFAULTS["capability_events_enabled"] is True
    assert load_config(env={})["capability_events_enabled"] is True
    assert load_config(env={"TBOT_CAPABILITY_EVENTS_ENABLED": "false"})[
        "capability_events_enabled"] is False

    desk = Desk()
    now = desk.step(market_open=False)
    app = _app(db, desk.ladder, capability_events_enabled=False)
    app._record_capability(now)
    assert _rows(db) == []

    class Untouchable:
        def execute(self, *a, **k):
            raise AssertionError("the writer touched the store with its switch off")

    app.conn = Untouchable()
    app._record_capability(now)                        # returns before any read


def test_a_read_only_application_writes_no_level_event(db):
    """`--status` runs beside the live service and must write nothing it owns."""
    desk = Desk()
    now = desk.step(market_open=False)
    app = _app(db, desk.ladder)
    app.read_only = True
    app._record_capability(now)
    assert _rows(db) == []


def test_a_bare_application_with_no_ladder_cannot_stop_a_cycle(db):
    """The status tests build an Application with a stub engine and no ladder."""
    app = _app(db, None)
    app.engine = SimpleNamespace()
    app._record_capability(NOW)                        # AttributeError swallowed
    assert _rows(db) == []


def test_nothing_in_the_trading_path_reads_capability_event():
    """A display table must never become an input to a decision."""
    decision_path = ("engine.py", "risk", "compute", "agents", "broker",
                     "data", "learning", "ops")
    offenders = []
    for path in SRC.rglob("*.py"):
        rel = path.relative_to(SRC)
        if str(rel).startswith(decision_path) and "capability_event" in path.read_text():
            offenders.append(str(rel))
    assert offenders == [], offenders


def test_this_change_added_no_schema_and_the_writer_uses_the_original_table():
    """No migration is needed: the table has had these four columns from day one."""
    conn = sqlite3.connect(":memory:")
    conn.executescript((SRC / "storage" / "schema.sql").read_text())
    cols = [r[1] for r in conn.execute("PRAGMA table_info(capability_event)")]
    assert cols == ["event_id", "at", "level", "reason"]
    conn.close()
    db_text = (SRC / "storage" / "db.py").read_text()
    assert "capability_event" not in db_text, (
        "db.py grew a migration for capability_event; IS-2 does not need one")


# --------------------------------------------------------- the call path
def _application_methods() -> dict[str, ast.FunctionDef]:
    tree = ast.parse(pathlib.Path(app_mod.__file__).read_text())
    cls = next(n for n in ast.walk(tree)
               if isinstance(n, ast.ClassDef) and n.name == "Application")
    return {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}


def test_the_level_writer_is_reached_from_run_once_after_the_tick():
    """A component built, tested and never called is not a feature."""
    methods = _application_methods()
    called = {n.func.attr for n in ast.walk(methods["_record_observability"])
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert "_record_capability" in called, (
        "the capability record has lost its caller")
    body = {n.func.id for n in ast.walk(methods["_record_capability"])
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "record_capability_event" in body

    lines = {}
    for node in ast.walk(methods["run_once"]):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            lines.setdefault(node.func.attr, node.lineno)
    assert "_record_capability" not in lines, (
        "run_once must reach the writer only through _record_observability, "
        "which is guarded and runs after the tick")
    assert lines["_record_observability"] > lines["tick"]


def test_a_real_cycle_writes_the_boot_row(tmp_path):
    """The AST test shows the call is written; this shows it runs.

    The first real cycle writes the boot row (L0, held while the first reading
    is confirmed). The second confirms L4 and writes one more. Three further
    real cycles leave the ladder where it is and the table must not grow:
    writing on every call would leave five rows, not two.
    """
    app = _quiet_app(tmp_path)
    try:
        assert app.config["capability_events_enabled"] is True
        counts = []
        for i in range(5):
            at = NOW + i * MINUTE
            app.registry.get("webull_chain").record_success(at, content_ts=at)
            app.run_once(at)
            counts.append(len(_rows(app.conn)))
        assert counts == [1, 2, 2, 2, 2], counts
        rows = _rows(app.conn)
        assert rows[0][1] == "L0" and rows[0][2].startswith("process start; ")
        assert dt.datetime.fromisoformat(rows[0][0]) == NOW   # the first cycle's
        assert rows[1][1] == "L4" == str(app.engine.ladder.level)
        assert not rows[1][2].startswith("process start")
    finally:
        app.close()


# ------------------------------------------------------------ the reader
def _status_app(db, tmp_path, **config):
    from typing import ClassVar

    app = app_mod.Application.__new__(app_mod.Application)
    app.config = {**DEFAULTS, "parquet_dir": str(tmp_path),
                  "sqlite_path": str(tmp_path / "t.sqlite3"), **config}
    app.conn = db

    class _Portfolio:
        cash = 500.0
        open_positions: ClassVar[list] = []
        closed_positions: ClassVar[list] = []

    class _Engine:
        portfolio = _Portfolio()
        drawdown_halt = None
        consecutive_loss_halt = None

    app.engine = _Engine()
    return app


def test_the_recorded_levels_are_visible_to_an_operator_in_eastern_time(
        db, tmp_path, capsys):
    """A writer only a developer can read; UTC printed under an ET label.

    14:00Z in September is 10:00 ET. The page must say 10:00, not 14:00.
    """
    when = dt.datetime(2026, 9, 18, 14, 0, 7, tzinfo=dt.UTC)
    assert when.astimezone(ET).hour == 10
    record_capability_event(db, when, "L3", "impaired: pr_newswire")
    app_mod._print_status(_status_app(db, tmp_path))
    out = capsys.readouterr().out

    assert "capability events: ON" in out
    assert "Fri 18 Sep 10:00:07 ET" in out
    assert "14:00:07" not in out
    assert "L3" in out and "impaired: pr_newswire" in out


def test_the_status_view_states_how_old_the_newest_level_row_is(
        db, tmp_path, capsys):
    """A held level shown as current while the process was asleep (2 Oct)."""
    stamp = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=125, seconds=30)
    record_capability_event(db, stamp, "L4", "all observed sources healthy")
    app_mod._print_status(_status_app(db, tmp_path))
    out = capsys.readouterr().out

    assert "newest row is 2 h 5 min old" in out
    assert "a stopped process writes nothing" in out
    assert "holds until the next row" in out


def test_the_status_view_says_the_recording_is_off_when_it_is_off(
        db, tmp_path, capsys):
    """Stale or absent data that looks fine (CLAUDE.md section 7)."""
    app_mod._print_status(_status_app(db, tmp_path,
                                      capability_events_enabled=False))
    out = capsys.readouterr().out
    assert "capability events: OFF" in out
    assert "capability events: ON" not in out


def test_the_status_view_with_no_rows_says_none_recorded_yet(db, tmp_path, capsys):
    app_mod._print_status(_status_app(db, tmp_path))
    out = capsys.readouterr().out
    assert "capability events: ON" in out
    assert "no level change recorded yet" in out


def test_the_status_print_is_unharmed_by_an_unreadable_store(
        db, tmp_path, capsys, monkeypatch):
    """The status print must never be the thing that fails.

    Two ways the capability block can meet a store it cannot read. A reader
    that raises (the contract says it never does, so this is the belt behind
    the braces) must be reported by name and must not take the print down; and
    a store whose connection is closed must not either.
    """
    def exploding_reader(conn, *, limit=20):
        raise sqlite3.DatabaseError("database disk image is malformed")

    monkeypatch.setattr(app_mod, "capability_events", exploding_reader)
    app_mod._print_status(_status_app(db, tmp_path))      # must not raise
    out = capsys.readouterr().out
    assert "capability events: ON" in out
    assert "capability events could not be read: DatabaseError" in out
    assert "no level change recorded yet" not in out, (
        "an unreadable store must not be reported as an empty one")
    monkeypatch.undo()

    broken = connect(tmp_path / "b.sqlite3")
    migrate(broken)
    broken.close()
    app_mod._print_status(_status_app(broken, tmp_path))  # must not raise
    assert "capability events" in capsys.readouterr().out


def test_the_writer_gives_the_model_and_the_trader_nothing_to_read(db):
    """The record is a time, a level and a reason; it holds no price or size.

    The signature is pinned, but a signature says nothing about what the
    function does, so the behaviour is pinned too: the writer touches no table
    but ``capability_event``, refuses a level that is not one of the five
    rungs (a price or a contract cannot be smuggled into the level field), and
    keeps the reason bounded.
    """
    params = list(inspect.signature(record_capability_event).parameters)
    assert params == ["conn", "at", "level", "reason"]

    def counts():
        tables = [r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%'")]
        return {t: db.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                for t in tables}

    before = counts()
    assert record_capability_event(db, NOW, "L3", "impaired: pr_newswire") is True
    after = counts()
    changed = {t for t in after if after[t] != before[t]}
    assert changed == {"capability_event"}, changed

    for smuggled in ("412.50", "BUY 3 TSLA 260C", "L3 qty=3", ""):
        assert record_capability_event(db, NOW + MINUTE, smuggled, "x") is False
    assert counts() == after, "a refused level still wrote something"
    assert _rows(db) == [(NOW.astimezone(dt.UTC).isoformat(), "L3",
                          "impaired: pr_newswire")]
