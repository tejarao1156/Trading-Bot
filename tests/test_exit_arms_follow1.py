"""EA-2-FOLLOW-1: the exit-arms shadow may never make the real path wait on the ledger.

Opus's review of EA-2 (``docs/audit/fix-EA-2-opus-review.md``) traced one defect and
three weak spots, all behind ``exit_arms_enabled``:

1. the shadow's ledger writes ran after the sells but BEFORE the standing-sell upkeep
   and the entries, and the deadline was checked once -- another thread holding the
   ledger lock for 2 s stretched a selling cycle from 0.03 s to 2.0 s;
2. ``test_the_exit_arms_switched_off_changed_nothing`` compared EA-2 with itself;
3. a zero-quantity fill on a flat contract left a zero-size lot;
4. a partial sell consumed lots in applied order, not fill-time order.

And the plan's ship-on policy: the shadow records and displays, it cannot change what
is bought, sold or sized, so it ships ON through a NEW key.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import ast
import datetime as dt
import io
import json
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

import pytest

import tbot.engine as _engine_module
import tbot.risk.exits as _exits_module
import tbot.storage.exit_shadow as shadow_module
from tbot.app import build
from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.config import DEFAULTS, ENV_OVERRIDES, load_config
from tbot.engine import EXIT_ARMS_FLUSH_BUDGET_S
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import write_lock
from tests import exit_arms_golden as golden
from tests.offline_support import load_tolerant_timeout
from tests.test_exit_arms_engine import OCC, Rig, _at

GOLDEN_PATH = Path(__file__).parent / "fixtures" / "exit_arms_golden_pre_ea2.json"

# ABSOLUTE bounds, deliberately not written in terms of EXIT_ARMS_FLUSH_BUDGET_S:
# a bound derived from the constant moves with the constant, so a flush that waited
# the whole 2 s hold would pass a test that said "budget + slack". These are
# generous against a loaded machine and tiny against the 2 s the review measured:
# a cycle that waited on the lock takes at least the hold time.
HOLD_S = 2.0
CYCLE_BOUND_S = 0.6              # a selling cycle with the ledger locked elsewhere
SLOW_CYCLE_BOUND_S = 0.8         # the same, with one 0.2 s write already in flight
EMPTY_BOUND_S = 0.5              # a cycle with nothing to write


class _Holder:
    """Another thread holding the ledger's write lock until told to let go (or for
    at most ``HOLD_S``, so a regression fails the assertion instead of hanging)."""

    def __init__(self, hold_s: float = HOLD_S):
        self._release = threading.Event()
        self._held = threading.Event()
        self._hold_s = hold_s
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        with write_lock():
            self._held.set()
            self._release.wait(self._hold_s)

    def __enter__(self):
        self._t.start()
        assert self._held.wait(5.0), "the holder never took the lock"
        return self

    def release(self):
        self._release.set()
        self._t.join(10.0)

    def __exit__(self, *exc):
        self.release()


def _selling_rig(tmp_path, **kw) -> Rig:
    """A held lot at minute 30 with the stop about to fire AND HOLD30 due the same
    cycle: the cycle that sells is also the cycle with shadow writes to make."""
    rig = Rig(tmp_path, dry_run=False, venue="simulator",
              broker=SimulatedBroker(clock=_at(0)), **kw)
    # Bought at 0.90, with the bid at 0.92 for the thirty minutes: $2 UP, so the loser-cut arms
    # added 13 Oct 2026 (CUT5 / CUT10: under the price, never up $5) stay quiet and the cycle that
    # sells is still the first with anything to write -- the premise of this whole file.
    rig.buy(0.90, _at(0), "lot1")
    for m in range(0, 30):
        rig.cycle(_at(m), 0.92)
    return rig


# ============================================================ the bounded wait
def test_the_flush_waited_on_a_held_lock_longer_than_the_stated_bound(tmp_path):
    """The stated bound, MEASURED rather than read off the constant: the lock is held
    for 2 s, the flush is the only thing that could wait on it, and the time the cycle
    loses to it is compared with the constant AND with an absolute quarter second. A
    constant raised to 3 s waits out the whole hold and fails the second bound."""
    (tmp_path / "held").mkdir()
    (tmp_path / "free").mkdir()
    held = _selling_rig(tmp_path / "held")
    free = _selling_rig(tmp_path / "free")
    t0 = time.monotonic()
    free.cycle(_at(30), 0.30)
    baseline = time.monotonic() - t0
    with _Holder() as holder:
        t0 = time.monotonic()
        held.cycle(_at(30), 0.30)
        waited = time.monotonic() - t0
        holder.release()
    lost = waited - baseline
    assert lost < 0.25 + 0.35, f"the flush made the cycle wait {lost:.2f}s on a held lock"
    assert lost < EXIT_ARMS_FLUSH_BUDGET_S + 0.35, (
        f"the cycle lost {lost:.2f}s, more than the stated {EXIT_ARMS_FLUSH_BUDGET_S}s")
    assert held.eng.exit_arms_health()["flush_budget_s"] == EXIT_ARMS_FLUSH_BUDGET_S


def test_a_locked_ledger_stretched_the_selling_cycle_with_the_exit_arms_on(tmp_path):
    """The review's measurement: another thread held ``write_lock()`` for 2 s and the
    selling cycle went from 0.027 s to 2.012 s, because the shadow's writes sat
    between the sell and the standing-sell upkeep. Now the shadow gives the lock a
    small fixed bound and then skips the cycle's writes."""
    rig = _selling_rig(tmp_path)
    with _Holder() as holder:
        t0 = time.monotonic()
        out = rig.cycle(_at(30), 0.30)
        elapsed = time.monotonic() - t0
        holder.release()
    assert out and "closed" in out[0], out
    assert not rig.pf.open_positions, "the real sell did not go out"
    assert elapsed < CYCLE_BOUND_S, (
        f"the selling cycle took {elapsed:.2f}s with the ledger lock held elsewhere: "
        "the shadow's writes delayed everything after the sell")


def test_a_skipped_exit_arm_write_vanished_when_the_ledger_was_locked(tmp_path):
    """Skipped is not dropped. The cycle that could not write counts the skip, says
    so in the cycle's findings, and the very same observations are written on the
    next cycle that can -- with the signal time they were decided at."""
    rig = _selling_rig(tmp_path)
    assert rig.eng.exit_arms_health()["cycles_skipped"] == 0
    with _Holder() as holder:
        rig.cycle(_at(30), 0.30)
        health = rig.eng.exit_arms_health()
        said = rig.eng.exit_findings()
        holder.release()
    assert rig.rows() == [], "a write got through a held lock"
    assert health["cycles_skipped"] == 1 and health["skip_streak"] == 1, health
    assert health["ops_pending"] >= 1, health
    assert health["ops_dropped"] == 0, health
    assert any("EXIT ARMS SKIPPED" in f for f in said), said
    rig.cycle(_at(31), 0.30)
    healed = rig.eng.exit_arms_health()
    assert healed["ops_pending"] == 0 and healed["skip_streak"] == 0, healed
    assert healed["cycles_skipped"] == 1, "the history of the skip was erased"
    h30 = [r for r in rig.verdicts("HOLD30")]
    assert [r.signal_at for r in h30] == [_at(30).isoformat()], (
        "the held-back verdict lost the moment it was decided")
    assert all(r.resolved and r.exit_reason == "stop" for r in rig.verdicts())


def test_a_ledger_held_open_by_another_process_stretched_the_selling_cycle(tmp_path):
    """The other kind of lock: a different process holds SQLite's own write lock, and
    the connection's 5 s ``busy_timeout`` would be spent inside one statement of the
    flush. The shadow takes the database's write lock itself, with the same small
    bound, or does not write."""
    rig = _selling_rig(tmp_path)
    other = sqlite3.connect(str(tmp_path / "ledger.sqlite3"), isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    try:
        t0 = time.monotonic()
        out = rig.cycle(_at(30), 0.30)
        elapsed = time.monotonic() - t0
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert out and "closed" in out[0], out
    assert elapsed < CYCLE_BOUND_S, (
        f"the selling cycle took {elapsed:.2f}s while another process held the "
        "ledger's write lock")
    assert rig.eng.exit_arms_health()["cycles_skipped"] == 1
    # And nothing was lost: the next cycle writes what this one deferred.
    rig.cycle(_at(31), 0.30)
    assert [r.signal_at for r in rig.verdicts("HOLD30")] == [_at(30).isoformat()]
    # The shared connection's patience is back where it was.
    assert rig.conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000


def test_a_slow_ledger_wrote_every_queued_shadow_row_in_one_cycle(tmp_path, monkeypatch):
    """A ledger that answers, slowly: each write takes 0.2 s and six verdicts are due.
    The flush stops at the budget, defers the rest (counted) and finishes them on the
    following cycles -- one cycle never absorbs the whole backlog."""
    real = shadow_module.record_exit_shadow_verdict

    def slow(conn, **kw):
        time.sleep(0.2)
        return real(conn, **kw)

    rig = Rig(tmp_path)
    for i in range(6):
        rig.buy(0.95, _at(0) + dt.timedelta(seconds=i), f"lot{i}")
    for m in range(1, 31):
        rig.cycle(_at(m), 0.92)
    monkeypatch.setattr(shadow_module, "record_exit_shadow_verdict", slow)
    t0 = time.monotonic()
    rig.cycle(_at(31), 0.92)           # all six HOLD30 are due
    elapsed = time.monotonic() - t0
    assert elapsed < SLOW_CYCLE_BOUND_S, (
        f"one cycle spent {elapsed:.2f}s writing a backlog of shadow rows")
    first = rig.eng.exit_arms_health()
    assert 0 < len(rig.verdicts("HOLD30")) < 6, "the flush did not stop at its budget"
    assert first["ops_pending"] >= 1 and first["cycles_skipped"] == 1, first
    for m in range(32, 44):
        rig.cycle(_at(m), 0.92)
    assert len(rig.verdicts("HOLD30")) == 6
    assert rig.eng.exit_arms_health()["ops_pending"] == 0
    assert rig.eng.exit_arms_health()["ops_dropped"] == 0


def test_a_full_outbox_dropped_shadow_observations_without_saying_so(tmp_path, monkeypatch):
    """A ledger that stays locked for many cycles fills the outbox; the cap drops the
    oldest. Each drop is counted, said in the cycle's findings, and the arm that lost
    its row decides again once the ledger is back -- never silently zero."""
    monkeypatch.setattr(_engine_module, "EXIT_ARMS_OUTBOX_MAX", 2)
    rig = Rig(tmp_path)
    for m in range(0, 29):
        if m < 4:
            rig.buy(0.95, _at(m), f"lot{m}")
        rig.cycle(_at(m), 0.92)
    said: list[str] = []
    with _Holder() as holder:
        for m in range(29, 36):        # HOLD30 comes due for lots 0..3 on 30..33
            rig.cycle(_at(m), 0.92)
            said.extend(rig.eng.exit_findings())
        health = rig.eng.exit_arms_health()
        holder.release()
    assert health["ops_dropped"] >= 1, health
    assert health["ops_pending"] <= 2, health
    assert any("dropped" in f and "EXIT ARMS" in f for f in said), said
    for m in range(36, 48):
        rig.cycle(_at(m), 0.92)
    lots_with_a_row = {r.opened_at for r in rig.verdicts("HOLD30")}
    assert lots_with_a_row == {(_at(0) + dt.timedelta(minutes=i)).isoformat()
                               for i in range(4)}, (
        "a dropped observation was forgotten for ever instead of decided again")


def test_a_failed_commit_lost_the_shadow_batch_without_saying_so(tmp_path):
    """The batch is one transaction. If it cannot be committed nothing of it is in the
    ledger, so it must be kept and tried again -- not counted as written."""
    class FailsOneCommit:
        def __init__(self, inner):
            self._inner = inner
            self.failed = False

        def execute(self, sql, *args):
            if sql.strip().upper() == "COMMIT" and not self.failed:
                self.failed = True
                raise sqlite3.OperationalError("disk I/O error")
            return self._inner.execute(sql, *args)

        def __getattr__(self, name):
            return getattr(self._inner, name)

    rig = _selling_rig(tmp_path)
    proxy = FailsOneCommit(rig.conn)
    rig.eng.exit_shadow_conn = proxy
    rig.cycle(_at(30), 0.30)
    assert proxy.failed
    health = rig.eng.exit_arms_health()
    assert health["cycles_skipped"] == 1 and health["ops_written"] == 0, health
    assert health["ops_pending"] >= 1, health
    assert rig.rows() == [], "an uncommitted batch left rows behind"
    rig.cycle(_at(31), 0.30)
    assert [r.signal_at for r in rig.verdicts("HOLD30")] == [_at(30).isoformat()]
    assert rig.eng.exit_arms_health()["ops_written"] >= 1


def test_a_closed_ledger_raised_out_of_the_exit_arms_flush(tmp_path):
    """The flush never raises: a ledger that cannot be opened is a recorded failure of
    the write (once), the held-back writes are forgotten rather than piled up, and the
    arms decide again if a ledger ever comes back."""
    rig = _selling_rig(tmp_path)
    rig.conn.close()
    out = rig.cycle(_at(30), 0.30)
    assert out and "closed" in out[0], out
    said = rig.eng.exit_findings()
    assert any("EXIT ARMS FAILED (write begin" in f for f in said), said
    assert not any("settle" in f for f in said), (
        "the flush raised out to the settle guard instead of handling it")
    assert rig.eng.exit_arms_health()["ops_pending"] == 0


def test_an_empty_outbox_waited_on_a_locked_ledger(tmp_path):
    """With nothing to write the flush must not touch the ledger lock at all -- a
    held lock with an empty outbox is not a skipped cycle, and costs nothing."""
    rig = Rig(tmp_path)
    # $2 up (bought at 0.90): nothing is due at minute 5 -- not the loser-cut arms added 13 Oct
    # 2026, which would fire on a lot under its price at five minutes and make the outbox non-empty.
    rig.buy(0.90, _at(0), "lot1")
    for m in range(0, 5):
        rig.cycle(_at(m), 0.92)
    with _Holder() as holder:
        t0 = time.monotonic()
        rig.cycle(_at(5), 0.92)
        elapsed = time.monotonic() - t0
        holder.release()
    assert elapsed < EMPTY_BOUND_S
    assert rig.eng.exit_arms_health()["cycles_skipped"] == 0


# ================================================================ golden (OFF/ON)
def _golden() -> dict:
    return json.loads(GOLDEN_PATH.read_text())


def _ledger():
    from tbot.storage.db import connect, migrate
    tmp = tempfile.mkdtemp()
    conn = connect(Path(tmp) / "ledger.sqlite3")
    migrate(conn)
    return conn


def _first_difference(got: list[dict], want: list[dict]) -> str:
    for g, w in zip(got, want, strict=True):
        for key in w:
            if g[key] != w[key]:
                if isinstance(w[key], list):
                    for i, (a, b) in enumerate(zip(g[key], w[key], strict=False)):
                        if a != b:
                            return f"seed {w['seed']}: {key}[{i}]\n  got  {a!r}\n  want {b!r}"
                return f"seed {w['seed']}: {key}\n  got  {g[key]!r}\n  want {w[key]!r}"
    return "no difference found"


REPO = Path(__file__).resolve().parents[1]
BEFORE_EA2 = "14f03d7"


def _extract_tree_before_ea2(dest: Path) -> None:
    """The source of the commit before EA-2, pulled out of version control -- skipped
    (with the reason) only where there is no history to ask."""
    try:
        done = subprocess.run(
            ["git", "-C", str(REPO), "archive", "--format=tar", BEFORE_EA2, "src"],
            capture_output=True, timeout=load_tolerant_timeout(120), check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        pytest.skip(f"git is not usable here: {exc!r}")
    if done.returncode != 0:
        pytest.skip(f"commit {BEFORE_EA2} is not in this clone: {done.stderr[-200:]!r}")
    with tarfile.open(fileobj=io.BytesIO(done.stdout)) as tar:
        tar.extractall(dest, filter="data")


def test_the_golden_recording_was_made_on_the_tree_before_ea2(tmp_path):
    """The fixture is evidence only if it came from a tree that had never heard of the
    feature, and a ``recorded_on_commit`` string anyone can type proves nothing -- a
    fixture recorded on the EA-2 tree, or edited by hand, carries the same label. So
    the recording is REPRODUCED here: the source of ``14f03d7`` is pulled out of
    history, the same scripted sessions run on THAT tree's own engine in a fresh
    process, and the result must equal the fixture. The tree is also checked to be what
    it claims: no mention of the feature in it, and the engine that ran came from its
    directory."""
    data = _golden()
    assert data["recorded_on_commit"] == BEFORE_EA2
    assert data["seeds"] == list(golden.SEEDS) and data["cycles"] == golden.CYCLES
    assert all(s["orders"] for s in data["sessions"]), "a session that never sold proves nothing"
    assert sum(len(s["orders"]) for s in data["sessions"]) >= 50

    _extract_tree_before_ea2(tmp_path)
    old_src = tmp_path / "src"
    mentions = [str(p) for p in old_src.rglob("*.py") if "exit_arms" in p.read_text()]
    assert not mentions, f"the 'pre-EA-2' tree already knows the feature: {mentions}"
    program = (
        "import json, sys\n"
        f"sys.path.insert(0, {str(REPO)!r})\n"
        "from tests import exit_arms_golden as g\n"
        f"s = g.sessions(tree={str(tmp_path)!r})\n"
        "import tbot.engine as e\n"
        "print(json.dumps({'engine_file': e.__file__, 'sessions': s}))\n")
    ran = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True,
                         timeout=load_tolerant_timeout(300), cwd=str(REPO), check=False)
    assert ran.returncode == 0, ran.stderr[-1500:]
    out = json.loads(ran.stdout.strip().splitlines()[-1])
    assert Path(out["engine_file"]).resolve().is_relative_to(old_src.resolve()), (
        f"the recording ran on {out['engine_file']}, not on the old tree")
    assert out["sessions"] == data["sessions"], (
        "the fixture is not what the tree before EA-2 produces: "
        + _first_difference(out["sessions"], data["sessions"]))


_CHILD_CALLS = frozenset({"run", "call", "check_call", "check_output"})


def _child_process_calls(source: str) -> list[tuple[int, str, bool]]:
    """Every ``subprocess.run`` / ``call`` / ``check_call`` / ``check_output`` in
    ``source`` as ``(line, text, wrapped)``, where ``wrapped`` is true only when its
    ``timeout`` is a call of ``load_tolerant_timeout``. A missing timeout and a bare
    number are both unwrapped: the first can hang the suite, the second measures how
    busy the machine is instead of whether the child hung."""
    found: list[tuple[int, str, bool]] = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in _CHILD_CALLS
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "subprocess"):
            continue
        timeout = next((kw.value for kw in node.keywords if kw.arg == "timeout"), None)
        name = f"subprocess.{node.func.attr}"
        if timeout is None:
            found.append((node.lineno, f"{name}(...) with no timeout", False))
            continue
        wrapped = (isinstance(timeout, ast.Call) and isinstance(timeout.func, ast.Name)
                   and timeout.func.id == "load_tolerant_timeout")
        found.append((node.lineno, f"{name}(timeout={ast.unparse(timeout)})", wrapped))
    return sorted(found)


def test_the_exit_arms_golden_failed_only_under_machine_load():
    """The golden recording's two child processes -- ``git archive`` of the tree before
    EA-2 and the nested engine run that reproduces the fixture -- were guarded by
    ``timeout=120`` and ``timeout=300``. A constant measures how busy the machine is, not
    whether the child hung (the same shape refused the AC-3 gate on 28 Sep with
    ``TimeoutExpired 300.065 s``; the helper and its scan are in
    ``tests/test_a_hang_guard_was_a_constant_on_a_loaded_machine.py``), and the golden
    test asserts on decisions, never on duration. Both go through
    ``load_tolerant_timeout`` now; a child that really hangs still dies, at six times its
    base at most. A number written back in, or a child started with no limit at all,
    fails here and not at the next gate."""
    sites = _child_process_calls(Path(__file__).read_text(encoding="utf-8"))
    assert len(sites) >= 2, (
        f"the scan found {len(sites)} child-process call(s) in this file; the golden test "
        f"starts two, so it is not looking at them: {sites}")
    unwrapped = [f"line {line}: {text}" for line, text, wrapped in sites if not wrapped]
    assert not unwrapped, (
        "a child process in the exit-arms golden test is guarded by a fixed number of "
        "seconds (or by none), which measures the machine's load rather than a hang; "
        "wrap it in load_tolerant_timeout():\n  " + "\n  ".join(unwrapped))


def test_the_fixed_child_timeout_scan_sees_every_shape_it_was_written_for():
    """Control: a bare number, a missing timeout and a wrapped call are told apart, so
    the guard above cannot pass by reading nothing."""
    sample = ("import subprocess\n"
              "subprocess.run(['git'], timeout=120)\n"
              "subprocess.run(['x'])\n"
              "subprocess.check_output(['x'], timeout=load_tolerant_timeout(300))\n"
              "other.run(['x'], timeout=5)\n")
    assert _child_process_calls(sample) == [
        (2, "subprocess.run(timeout=120)", False),
        (3, "subprocess.run(...) with no timeout", False),
        (4, "subprocess.check_output(timeout=load_tolerant_timeout(300))", True),
    ]


def test_the_exit_arms_switched_off_changed_nothing_golden(monkeypatch):
    """Requirement zero, against a recording made BEFORE EA-2: with the switch off the
    order stream, every ``should_exit`` call and decision, every exit look, the book and
    the cash equal what the pre-EA-2 tree produced on the same scripted sessions.
    (``test_the_exit_arms_switched_off_changed_nothing`` compares EA-2 with itself and
    could not see a change EA-2 made to the old path.)

    **The ladder's exact-edge fix is held off here (LADDER-EDGE, 21 Nov 2026).** The recording is the
    tree before EA-2, which compared a float ratio: a bid at exactly -50% did not stop. The ladder now
    stops at the exact edge (``tbot.risk.exits.EDGE_TOLERANCE``), which changes seed 3's decisions and
    nothing about the exit arms. This test asks what EA-2 changed, so the margin is set to zero and the
    comparison is like with like; the edge itself is pinned by
    ``tests/test_a_mark_at_exactly_the_ladder_target_missed_the_target.py``."""
    monkeypatch.setattr(_exits_module, "EDGE_TOLERANCE", 0.0)
    want = _golden()["sessions"]
    got = golden.sessions()                                  # the shipped default
    assert got == want, _first_difference(got, want)
    explicit = golden.sessions(exit_arms_enabled=False, exit_shadow_conn=_ledger())
    assert explicit == want, _first_difference(explicit, want)


def test_the_exit_arms_switched_on_changed_no_decision_golden(monkeypatch):
    """The ship-on proof: with the shadow ON and a real ledger, the bot's decisions are
    identical to the pre-EA-2 recording -- the same sells at the same prices for the
    same reasons -- and the shadow wrote its evidence beside them.

    The flush waits 0.10 s for the ledger lock, and on a machine running several suites
    that wait expires before the lock holder is scheduled, the cycle records ``EXIT ARMS
    SKIPPED`` among its findings, and ``got`` no longer equals ``want``: a failure about
    the machine's load, not about a decision. The budget is raised for THIS test only, so
    a lock that is merely slow is waited out and the comparison is about decisions.
    Every assertion stands, and the bound itself is still held to its real value by
    ``test_the_flush_waited_on_a_held_lock_longer_than_the_stated_bound``, which this
    does not touch. ``tbot.engine`` reads the module global at each call, so the patch
    takes effect without a rebuild; ``test_a_lock_held_past_the_real_budget_...`` below
    is the control that shows the patch is what makes the difference.

    The ladder's exact-edge margin is held off for the reason given in
    ``test_the_exit_arms_switched_off_changed_nothing_golden``: the recording predates it."""
    monkeypatch.setattr(_exits_module, "EDGE_TOLERANCE", 0.0)
    monkeypatch.setattr(_engine_module, "EXIT_ARMS_FLUSH_BUDGET_S", 30.0)
    want = _golden()["sessions"]
    conn = _ledger()
    # The contention a loaded machine supplies by accident is supplied here on purpose:
    # another thread holds the ledger's write lock for a full second from the moment the
    # sessions start, so the first flush meets a held lock on a quiet machine too. With
    # the budget at its real 0.10 s that flush gives up, the cycle records ``EXIT ARMS
    # SKIPPED`` and ``got != want`` -- so dropping the patch above fails THIS test, not
    # only the control below. At 30 s the flush waits the second out and nothing differs.
    with _Holder(hold_s=1.0) as holder:
        got = golden.sessions(exit_arms_enabled=True, exit_shadow_conn=conn)
        holder.release()
    assert got == want, _first_difference(got, want)
    assert shadow_module.load_exit_shadow(conn), "control: the shadow wrote nothing"


def test_a_lock_held_past_the_real_budget_is_waited_out_by_the_load_tolerant_budget(
        tmp_path, monkeypatch):
    """The control for the golden test above: the finding it asserts absent IS reachable
    on a busy machine, and raising the budget is what removes it.

    The same lock, held for 0.5 s (five times the real budget, as a loaded machine
    makes a 0.1 s stall), is met by two cycles. At the shipped 0.10 s the shadow gives
    up and says so; at 30 s -- what the golden test patches in -- it waits the 0.5 s and
    writes. Without this, the golden test's tolerance could be a patch of a name nothing
    reads, and nothing would show it."""
    (tmp_path / "real").mkdir()
    (tmp_path / "patient").mkdir()
    real = _selling_rig(tmp_path / "real")
    with _Holder(hold_s=0.5) as holder:
        real.cycle(_at(30), 0.30)
        said = real.eng.exit_findings()
        holder.release()
    assert any("EXIT ARMS SKIPPED" in f for f in said), (
        f"a lock held for 0.5 s was met at the real budget without a skip: {said}")

    monkeypatch.setattr(_engine_module, "EXIT_ARMS_FLUSH_BUDGET_S", 30.0)
    patient = _selling_rig(tmp_path / "patient")
    with _Holder(hold_s=0.5) as holder:
        patient.cycle(_at(30), 0.30)
        said = patient.eng.exit_findings()
        holder.release()
    assert not any("EXIT ARMS SKIPPED" in f for f in said), said
    assert patient.rows(), "the shadow waited for the lock and then wrote nothing"


# ===================================================================== the lots
T = dt.datetime(2026, 9, 28, 9, 47, tzinfo=dt.UTC)


def _fill(qty: int, at: dt.datetime, price: float = 1.0, venue: str = "webull") -> Fill:
    return Fill(occ_symbol=OCC, quantity=qty, price=price, fees=0.05, filled_at=at,
                spread_at_fill=0.04, venue=venue)


def test_a_zero_quantity_fill_on_a_flat_contract_left_a_zero_size_lot():
    pf = Portfolio(starting_cash=10_000.0)
    pf.apply_fill(_fill(0, T), fill_key="z1")
    pos = pf.positions.get(OCC)
    assert pos is None or not pos.lots, f"a flat position kept {pos.lots if pos else None}"
    # A zero-quantity fill on a position that IS held changes no lot either.
    pf.apply_fill(_fill(1, T + dt.timedelta(minutes=1)), fill_key="b1")
    before = pf.positions[OCC].lots
    pf.apply_fill(_fill(0, T + dt.timedelta(minutes=2)), fill_key="z2")
    assert pf.positions[OCC].lots == before
    assert all(lot.quantity != 0 for lot in pf.positions[OCC].lots)
    # A real fill after a zero one opens a normal one-lot position.
    flat = Portfolio(starting_cash=10_000.0)
    flat.apply_fill(_fill(0, T), fill_key="z")
    flat.apply_fill(_fill(1, T + dt.timedelta(minutes=1)), fill_key="b")
    assert [lot.quantity for lot in flat.positions[OCC].lots] == [1]


def test_a_partial_sell_consumed_lots_in_applied_order_not_fill_time_order():
    """Two buys applied out of time order, then a sell of one contract. The contract
    sold is the one bought at 09:47, whichever was applied first -- as a restarted
    process (which replays the ledger in ``filled_at`` order) would have it."""
    live = Portfolio(starting_cash=10_000.0)
    live.apply_fill(_fill(1, T + dt.timedelta(minutes=8), 1.10), fill_key="late")
    live.apply_fill(_fill(1, T, 1.00), fill_key="early")
    live.apply_fill(_fill(-1, T + dt.timedelta(minutes=20), 1.20), fill_key="sell")
    left = live.positions[OCC].lots
    assert [(lot.filled_at, lot.quantity) for lot in left] == [
        (T + dt.timedelta(minutes=8), 1)], (
        "the partial sell consumed the lot bought later because it was applied first")

    replayed = Portfolio(starting_cash=10_000.0)
    replayed.apply_fill(_fill(1, T, 1.00), fill_key="early")
    replayed.apply_fill(_fill(1, T + dt.timedelta(minutes=8), 1.10), fill_key="late")
    replayed.apply_fill(_fill(-1, T + dt.timedelta(minutes=20), 1.20), fill_key="sell")
    assert replayed.positions[OCC].lots == live.positions[OCC].lots, (
        "a live process and a restarted one disagree about which lot was sold")


def test_lots_stay_oldest_first_whatever_order_they_were_applied_in():
    pf = Portfolio(starting_cash=10_000.0)
    for minutes, key in ((8, "c"), (0, "a"), (3, "b")):
        pf.apply_fill(_fill(1, T + dt.timedelta(minutes=minutes)), fill_key=key)
    times = [lot.filled_at for lot in pf.positions[OCC].lots]
    assert times == sorted(times)
    # `opened_at` keeps the meaning it always had: the first fill APPLIED.
    assert pf.positions[OCC].opened_at == T + dt.timedelta(minutes=8)


# ============================================================ ship-on (new key)
SHIP_ON_KEY = "exit_arms_shadow_enabled"


def test_the_exit_arms_shadow_ships_on_through_a_new_key():
    """A stale ``exit_arms_enabled = false`` row is already in the live settings table
    (``settings.seed`` wrote it ``ON CONFLICT DO NOTHING``), and a row outranks a changed
    default -- so the switch that ships ON is a key nobody has seen."""
    assert DEFAULTS[SHIP_ON_KEY] is True
    assert load_config(env={})[SHIP_ON_KEY] is True
    assert DEFAULTS["exit_arms_enabled"] is False, "the audited key must stay defined"
    assert ENV_OVERRIDES["TBOT_EXIT_ARMS_SHADOW_ENABLED"] == SHIP_ON_KEY


def test_the_one_line_rollback_turned_the_exit_arms_shadow_off():
    app = build({"TBOT_DATA_DIR": tempfile.mkdtemp(),
                 "TBOT_EXIT_ARMS_SHADOW_ENABLED": "false"})
    try:
        assert app.engine.exit_arms_enabled is False
        assert app.config["exit_arms_enabled"] is False, "the old key must say what runs"
        assert app.engine.exit_shadow_conn is not None, "the ledger handle is not the switch"
    finally:
        app.close()


def _stale_row_dir(row: dict) -> str:
    """A data dir whose last-known-good settings file holds ``row`` -- the same file
    ``ConfigTable.load`` falls back to, read through the same loader and validator
    ``build`` uses. This is how the live host's stale ``exit_arms_enabled = false``
    row reaches the config (a row outranks a changed default)."""
    data_dir = tempfile.mkdtemp()
    (Path(data_dir) / "config_cache.json").write_text(json.dumps(row))
    return data_dir


def test_a_stale_false_row_for_the_old_key_switched_the_shadow_off():
    """The shipped build has the shadow ON even when the settings table holds the stale
    ``exit_arms_enabled = false`` row, and says so to every reader of the old key."""
    app = build({"TBOT_DATA_DIR": _stale_row_dir({"exit_arms_enabled": False})})
    try:
        assert app.engine.exit_arms_enabled is True
        assert app.dashboard.config["exit_arms_enabled"] is True, (
            "the dashboard still reads the old key and would say 'switched off' of a "
            "shadow that is running")
        assert app.config["exit_arms_enabled"] is True
    finally:
        app.close()


def test_the_engine_was_wired_to_the_old_key_with_the_stale_row(monkeypatch):
    """The engine must take the NEW key. The mirror line in ``build`` makes the old key
    agree with it, which would hide an engine wired to the old key -- so the mirror is
    taken out of play here (writes to the old key are ignored) and the stale row is
    left to say ``false``. Only an engine reading the new key still runs the shadow."""
    import tbot.app as app_mod

    real = app_mod.apply_overlay

    class NoMirror(dict):
        def __setitem__(self, key, value):
            if key != "exit_arms_enabled":
                super().__setitem__(key, value)

    monkeypatch.setattr(app_mod, "apply_overlay",
                        lambda *a, **kw: NoMirror(real(*a, **kw)))
    app = build({"TBOT_DATA_DIR": _stale_row_dir({"exit_arms_enabled": False})})
    try:
        assert app.config["exit_arms_enabled"] is False, "control: the stale row won"
        assert app.config["exit_arms_shadow_enabled"] is True
        assert app.engine.exit_arms_enabled is True, (
            "the engine is wired to the key with the stale row")
    finally:
        app.close()


def test_the_env_pin_on_the_old_key_does_not_switch_the_shadow_off():
    """The same stale ``false``, arriving through the environment instead of a row."""
    app = build({"TBOT_DATA_DIR": tempfile.mkdtemp(), "TBOT_EXIT_ARMS_ENABLED": "false"})
    try:
        assert app.engine.exit_arms_enabled is True
        assert app.dashboard.config["exit_arms_enabled"] is True
    finally:
        app.close()
