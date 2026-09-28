"""Group G4 (§8) of docs/audit/DESIGN-controlled-replay.md:
`research/controlled_replay/orchestrate.py` -- exports, the harness venv,
the paired schedule, and the BOOT/CYCLE/FILL?/STOP pipe protocol.

Same discipline as every other group in this package: fakes and injected
`run` callables only, never a real `git`, a real venv, a real subprocess
running `tbot`, or the live ledger (`SubprocessArmTransport`'s own
round-trip test is the one exception, and it spawns a tiny stdlib-only
Python one-liner, never `tbot`).
"""

from __future__ import annotations

import dataclasses as dc
import datetime as dt
import subprocess
import sys
import threading
from zoneinfo import ZoneInfo

import pytest

from research.controlled_replay import isolation, seams
from research.controlled_replay import orchestrate as m
from research.controlled_replay.fill_oracle import (
    FillOracleConfig,
    ReplayLeg,
    ReplayOrder,
    ReplayQuote,
    Side,
)

ET = ZoneInfo("America/New_York")


def _at(hour: int, minute: int, second: int = 0, day: int = 21) -> dt.datetime:
    return dt.datetime(2026, 9, day, hour, minute, second, tzinfo=ET)


# ---------------------------------------------------------------------------
# §2 H1 / F11: exports and dedup
# ---------------------------------------------------------------------------


class _FakeRun:
    """Records every command it was asked to run; never touches the OS."""

    def __init__(self, stdout_by_prefix: dict[tuple, str | bytes] | None = None):
        self.calls: list[list[str]] = []
        self._stdout_by_prefix = stdout_by_prefix or {}

    def __call__(self, args, **kwargs):
        self.calls.append(list(args))
        for prefix, stdout in self._stdout_by_prefix.items():
            if tuple(args[: len(prefix)]) == prefix:
                return subprocess.CompletedProcess(args, 0, stdout=stdout, stderr=b"")
        return subprocess.CompletedProcess(args, 0, stdout=b"", stderr=b"")


def test_tree_identity_reads_git_rev_parse_sha_colon_src():
    run = _FakeRun({("git", "-C", "/repo", "rev-parse", "abc123:src"): "deadbeef\n"})
    identity = m.tree_identity("abc123", repo_root="/repo", run=run)
    assert identity == "deadbeef"
    assert run.calls == [["git", "-C", "/repo", "rev-parse", "abc123:src"]]


def test_dedupe_exports_shares_one_export_for_identical_src_trees():
    """F11: "SHAs with identical src share one export... 93f7ddf through
    09cae47 equal 6c82df1." Two SHAs with the same tree identity must map
    to the same canonical SHA."""
    identities = {"sha_a": "tree1", "sha_b": "tree1", "sha_c": "tree2"}

    def fake_identity(sha, *, repo_root, run):
        return identities[sha]

    mapping = m.dedupe_exports(
        ["sha_a", "sha_b", "sha_c"], repo_root="/repo", run=lambda *_a, **_k: None,
        identity_of=fake_identity,
    )
    assert mapping == {"sha_a": "sha_a", "sha_b": "sha_a", "sha_c": "sha_c"}


def test_export_source_tree_ran_git_before_checking_the_destination(tmp_path):
    """H1: the destination guard must run *before* any `git`/`tar` command,
    not after. A version that checked afterward could not undo a `git
    archive` already written into the repo.
    """
    run = _FakeRun()
    inside_repo = tmp_path / "repo" / ".claude" / "worktrees" / "bad-export"
    repo_root = tmp_path / "repo"
    repo_root.mkdir()

    with pytest.raises(isolation.WorktreeInsideRepo):
        m.export_source_tree("deadbeef", inside_repo, repo_root=repo_root, run=run)

    # The regression this guards: `run` must never have been called at all.
    assert run.calls == []


def test_export_source_tree_archives_and_extracts_outside_the_repo(tmp_path):
    run = _FakeRun({("git", "-C", str(tmp_path / "repo"), "archive"): b"TARDATA"})
    dest = tmp_path / "scratch" / "export-1"
    repo_root = tmp_path / "repo"
    repo_root.mkdir()

    result = m.export_source_tree("deadbeef", dest, repo_root=repo_root, run=run)

    assert result == dest
    assert dest.is_dir()
    git_call, tar_call = run.calls
    assert git_call[:3] == ["git", "-C", str(repo_root)]
    assert tar_call[0] == "tar"
    assert str(dest) in tar_call


# ---------------------------------------------------------------------------
# §2 H7: the harness venv must never install tbot
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [["tbot"], ["-e ."], ["tbot @ file:///repo"], ["-e."]])
def test_the_harness_venv_installed_the_arms_own_tbot_package(bad, tmp_path):
    """H7: "the harness builds its own venv... with no tbot installed."
    Building the harness venv from a requirements list that names `tbot`
    itself (or an editable install of this repo) would pin the
    orchestrator's own interpreter to one arm's code -- exactly the F12
    defect ("any interpreter using [the repo's `.venv`] imports HEAD
    whatever PYTHONPATH says") this guard exists to keep out of the one
    venv that must never be pinned to either arm.
    """
    run = _FakeRun()
    with pytest.raises(ValueError, match="H7"):
        m.build_harness_venv(tmp_path / "venv", requirements=bad, python=sys.executable, run=run)
    assert run.calls == []


def test_the_harness_venv_accepts_ordinary_requirements(tmp_path):
    run = _FakeRun()
    m.build_harness_venv(
        tmp_path / "venv", requirements=["freezegun>=1.4"], python=sys.executable, run=run
    )
    assert any(call[:2] == [sys.executable, "-m"] for call in run.calls)
    assert any("pip" in call[0] for call in run.calls)


# ---------------------------------------------------------------------------
# §4.1: the paired boot/cycle schedule
# ---------------------------------------------------------------------------


def _old_schedule() -> m.SessionSchedule:
    return m.SessionSchedule(
        segments=(
            m.Segment(sha="1ff0438", boot_at=_at(6, 0, 16), cycles=(_at(6, 1, 0), _at(6, 2, 0))),
            m.Segment(sha="de2377a", boot_at=_at(10, 40, 25), cycles=(_at(10, 41, 0),)),
        )
    )


def test_segment_rejects_a_cycle_before_its_own_boot_instant():
    with pytest.raises(ValueError, match="precedes"):
        m.Segment(sha="x", boot_at=_at(10, 0), cycles=(_at(9, 59),))


def test_new_arm_schedule_matching_keeps_every_boot_and_cycle_instant():
    old = _old_schedule()
    new = m.new_arm_schedule_matching(old, "20b69fe")
    assert new.boot_instants() == old.boot_instants()
    assert new.all_cycles() == old.all_cycles()
    assert {s.sha for s in new.segments} == {"20b69fe"}
    m.assert_schedules_share_boot_instants(old, new)  # must not raise


def test_a_boot_restart_schedule_differed_between_the_two_arms():
    """§4.1: "Restarts are held equal in both arms... holding them fixed is
    what makes the comparison controlled." A NEW schedule built with a
    dropped or shifted boot instant must be caught, not silently compared
    as if it were controlled.
    """
    old = _old_schedule()
    new = m.new_arm_schedule_matching(old, "20b69fe")
    tampered = dc.replace(
        new,
        segments=(
            # Shifted a few seconds later than OLD's boot, but still before
            # its own cycles -- a shift too small to trip Segment's own
            # "cycle before boot" check, so this exercises the
            # cross-schedule invariant specifically, not that unrelated one.
            dc.replace(new.segments[0], boot_at=_at(6, 0, 17)),
            new.segments[1],
        ),
    )
    with pytest.raises(m.ScheduleMismatch):
        m.assert_schedules_share_boot_instants(old, tampered)


# ---------------------------------------------------------------------------
# §4.3: the wire protocol
# ---------------------------------------------------------------------------


def test_encode_decode_message_round_trips():
    msg = {"type": "CYCLE", "at": "2026-09-21T09:30:00-04:00", "inputs": [1, 2, 3]}
    line = m.encode_message(msg)
    assert line.endswith("\n")
    assert m.decode_message(line) == msg


def test_decode_message_rejects_an_empty_line():
    with pytest.raises(ValueError):
        m.decode_message("")


def test_order_and_fill_decision_message_round_trip():
    order = ReplayOrder(
        order_id="o1",
        legs=[ReplayLeg(occ_symbol="TSLA260925C00400000", side=Side.BUY, ratio=1)],
        quantity=1, limit_price=1.42, decided_at=_at(9, 30), decision_source="cboe_delayed",
    )
    restored = m.message_to_order(m.order_to_message(order))
    assert restored == order

    config = FillOracleConfig()
    quote = ReplayQuote(
        occ_symbol="TSLA260925C00400000", source="cboe_delayed", ingest_ts=_at(9, 31),
        data_age_s=900.0, bid=1.38, ask=1.42, bid_size=10, ask_size=10,
    )
    from research.controlled_replay.fill_oracle import FillOracle

    decision = FillOracle(config).decide(order, {order.legs[0].occ_symbol: [quote]})
    restored_decision = m.message_to_fill_decision(m.fill_decision_to_message(decision))
    assert restored_decision == decision


# ---------------------------------------------------------------------------
# §4.3 drive_segment: H8 at the wire boundary, FILL? handling, STOP
# ---------------------------------------------------------------------------


class _FakeTransport:
    def __init__(self, scripted_replies: list[dict]):
        self.sent: list[dict] = []
        self._replies = list(scripted_replies)

    def send(self, msg):
        self.sent.append(msg)

    def recv(self):
        return self._replies.pop(0)


class _FakeTransportWithClose(_FakeTransport):
    """Same fake, plus a `close()` a test can observe -- most of this
    module's fakes have no `close` at all (matching the real `ArmTransport`
    `Protocol`, which does not require one), so this one exists
    specifically to prove `drive_segment` calls it when it is there.
    """

    def __init__(self, scripted_replies: list[dict]):
        super().__init__(scripted_replies)
        self.closed = False

    def close(self):
        self.closed = True


def test_drive_segment_closes_the_transport_after_stop():
    """MAJOR regression: `drive_segment` sent `STOP` but never called
    `transport.close()`, so a real `SubprocessArmTransport` was never
    waited on or reaped -- leaking a process-table entry and three pipe
    file descriptors per segment. Design §4.1's own boot schedule runs up
    to 13 segments per session across 5 sessions x 2 arms: 100+ leaked
    subprocesses in one harness run.
    """
    segment = m.Segment(sha="x", boot_at=_at(9, 30), cycles=(_at(9, 31),))
    transport = _FakeTransportWithClose(
        [
            {"type": "READY", "probe": {}},
            {"type": "RESULT", "at": _at(9, 31).isoformat()},
        ]
    )
    m.drive_segment(
        transport, segment, env={}, inputs_by_cycle={_at(9, 31): []},
        fill_router=lambda _o: {"order_id": "x", "status": "filled", "fills": []},
    )
    assert transport.sent[-1]["type"] == "STOP"
    assert transport.closed is True


def test_drive_segment_tolerates_a_transport_with_no_close():
    """The `ArmTransport` `Protocol` does not require `close` (most fakes
    in this module have none), so `drive_segment` must not raise just
    because a transport it was handed happens not to have one.
    """
    segment = m.Segment(sha="x", boot_at=_at(9, 30), cycles=(_at(9, 31),))
    transport = _FakeTransport(
        [
            {"type": "READY", "probe": {}},
            {"type": "RESULT", "at": _at(9, 31).isoformat()},
        ]
    )
    results = m.drive_segment(
        transport, segment, env={}, inputs_by_cycle={_at(9, 31): []},
        fill_router=lambda _o: {"order_id": "x", "status": "filled", "fills": []},
    )
    assert len(results) == 1


def test_drive_segment_runs_boot_cycle_fill_result_stop_in_order():
    segment = m.Segment(sha="x", boot_at=_at(9, 30), cycles=(_at(9, 31),))
    transport = _FakeTransport(
        [
            {"type": "READY", "probe": {}},
            {"type": "FILL?", "order": {"order_id": "o1"}},
            {"type": "RESULT", "at": _at(9, 31).isoformat(), "level": "L4"},
        ]
    )
    fill_calls = []

    def fill_router(order_msg):
        fill_calls.append(order_msg)
        return {"order_id": "o1", "status": "filled", "fills": []}

    results = m.drive_segment(
        transport, segment, env={}, inputs_by_cycle={_at(9, 31): []}, fill_router=fill_router
    )

    assert [msg["type"] for msg in transport.sent] == ["BOOT", "CYCLE", "FILL", "STOP"]
    assert fill_calls == [{"order_id": "o1"}]
    assert results == [{"type": "RESULT", "at": _at(9, 31).isoformat(), "level": "L4"}]


def test_an_arm_process_held_data_from_after_its_clock():
    """§4.3/H8, at the wire boundary: `drive_segment` must reject an input
    stamped after its own cycle *before* the CYCLE message is ever sent --
    an arm process must never even be handed a byte from the future,
    whatever the (already-tested, in-process) arm-side guard would then do
    with it.
    """
    segment = m.Segment(sha="x", boot_at=_at(9, 30), cycles=(_at(9, 31),))
    transport = _FakeTransport([{"type": "READY", "probe": {}}])
    future_item = {"visible_at": _at(9, 32), "payload": "from the future"}

    with pytest.raises(isolation.FutureDataHeld):
        m.drive_segment(
            transport, segment, env={}, inputs_by_cycle={_at(9, 31): [future_item]},
            fill_router=lambda _o: {"order_id": "x", "status": "filled", "fills": []},
        )

    # The CYCLE (and anything after it) must never have been sent.
    assert [msg["type"] for msg in transport.sent] == ["BOOT"]


def test_drive_segment_raises_when_fill_requests_never_resolve():
    segment = m.Segment(sha="x", boot_at=_at(9, 30), cycles=(_at(9, 31),))
    transport = _FakeTransport(
        [{"type": "READY", "probe": {}}] + [{"type": "FILL?", "order": {"order_id": "o1"}}] * 3
    )
    with pytest.raises(m.FillRequestUnanswered):
        m.drive_segment(
            transport, segment, env={}, inputs_by_cycle={_at(9, 31): []},
            fill_router=lambda _o: {"order_id": "o1", "status": "filled", "fills": []},
            max_fill_exchanges_per_cycle=3,
        )


def test_arm_process_client_runs_every_segment_of_a_schedule():
    schedule = _old_schedule()
    replies_by_segment = {
        schedule.segments[0].boot_at: [
            {"type": "READY", "probe": {}},
            {"type": "RESULT", "at": _at(6, 1, 0).isoformat()},
            {"type": "RESULT", "at": _at(6, 2, 0).isoformat()},
        ],
        schedule.segments[1].boot_at: [
            {"type": "READY", "probe": {}},
            {"type": "RESULT", "at": _at(10, 41, 0).isoformat()},
        ],
    }
    built_transports = []

    def transport_factory(segment):
        t = _FakeTransport(replies_by_segment[segment.boot_at])
        built_transports.append(t)
        return t

    client = m.ArmProcessClient(
        transport_factory=transport_factory,
        fill_router=lambda _o: {"order_id": "x", "status": "filled", "fills": []},
    )
    results = client.run_schedule(schedule, inputs_by_cycle={})

    assert len(results) == 3
    assert len(built_transports) == 2
    assert [msg["type"] for msg in built_transports[0].sent] == ["BOOT", "CYCLE", "CYCLE", "STOP"]


# ---------------------------------------------------------------------------
# §5: exactly one shared FillOracle for the whole session
# ---------------------------------------------------------------------------


def test_the_orchestrator_built_two_fill_oracles_for_one_session():
    """§5: "One FillOracle in the orchestrator, one configuration, one
    hash, used by both arms." Driving OLD's and NEW's segments through the
    *same* router returned by one `build_shared_fill_router` call must
    produce identical `oracle_hash` values on both arms' fills -- the
    mistake this guards against is calling `build_shared_fill_router`
    twice (once per arm), which -- even with configs that compare equal --
    would be two different `FillOracle` objects, defeating
    `test_the_two_arms_were_filled_by_different_models`'s whole point one
    layer up.
    """
    occ = "TSLA260925C00400000"
    quote = ReplayQuote(
        # effective_at = ingest_ts - data_age_s = 9:46:00 - 900s = 9:31:00,
        # strictly after both orders' 9:30:30 decision instant.
        occ_symbol=occ, source="cboe_delayed", ingest_ts=_at(9, 46), data_age_s=900.0,
        bid=1.38, ask=1.42, bid_size=10, ask_size=10,
    )
    market = {occ: [quote]}
    oracle, router = m.build_shared_fill_router(market=market)

    def order_msg(order_id, decided_at):
        order = ReplayOrder(
            order_id=order_id, legs=[ReplayLeg(occ_symbol=occ, side=Side.BUY, ratio=1)],
            quantity=1, limit_price=1.50, decided_at=decided_at,
        )
        return m.order_to_message(order)

    old_segment = m.Segment(sha="1ff0438", boot_at=_at(9, 30), cycles=(_at(9, 30, 30),))
    new_segment = m.Segment(sha="20b69fe", boot_at=_at(9, 30), cycles=(_at(9, 30, 30),))

    old_transport = _FakeTransport(
        [{"type": "READY", "probe": {}}, {"type": "FILL?", "order": order_msg("old-1", _at(9, 30, 30))},
         {"type": "RESULT", "at": _at(9, 30, 30).isoformat()}]
    )
    new_transport = _FakeTransport(
        [{"type": "READY", "probe": {}}, {"type": "FILL?", "order": order_msg("new-1", _at(9, 30, 30))},
         {"type": "RESULT", "at": _at(9, 30, 30).isoformat()}]
    )

    m.drive_segment(old_transport, old_segment, env={}, inputs_by_cycle={}, fill_router=router)
    m.drive_segment(new_transport, new_segment, env={}, inputs_by_cycle={}, fill_router=router)

    old_fill_msg = next(msg for msg in old_transport.sent if msg["type"] == "FILL")
    new_fill_msg = next(msg for msg in new_transport.sent if msg["type"] == "FILL")
    assert old_fill_msg["fills"][0]["oracle_hash"] == oracle.config_hash
    assert new_fill_msg["fills"][0]["oracle_hash"] == oracle.config_hash
    assert old_fill_msg["fills"][0]["oracle_hash"] == new_fill_msg["fills"][0]["oracle_hash"]


# ---------------------------------------------------------------------------
# extract_targets_from_app
# ---------------------------------------------------------------------------


class _FakeDashboard:
    def __init__(self):
        self.chain_router = object()
        self.spot_rotation = type("Rotation", (), {"sources": []})()


class _FakeApp:
    def __init__(self):
        self.dashboard = _FakeDashboard()
        self.engine = object()


def test_extract_targets_from_app_reads_dashboard_and_engine_off_the_app():
    app = _FakeApp()
    targets = m.extract_targets_from_app(
        app, bar_intraday_client=object(), bar_daily_client=object(),
        quote_client=object(), broker_cls=object,
    )
    assert targets.app is app
    assert targets.engine is app.engine
    assert targets.dashboard is app.dashboard
    assert targets.spot_rotation is app.dashboard.spot_rotation


def test_extract_targets_from_app_never_guesses_a_missing_dashboard():
    class NoDashboard:
        engine = object()

    targets = m.extract_targets_from_app(NoDashboard())
    assert targets.dashboard is None
    assert targets.spot_rotation is None


# ---------------------------------------------------------------------------
# run_arm_worker: the arm-process main loop, driven with in-memory fakes
# ---------------------------------------------------------------------------


class _WorkerFakeRouter:
    def __init__(self):
        self.fetch = lambda now: "recorded-selection"


class _WorkerFakeDashboard:
    def __init__(self):
        self.chain_router = _WorkerFakeRouter()


class _WorkerFakeApp:
    def __init__(self, broker):
        self.dashboard = _WorkerFakeDashboard()
        self.broker = broker

    def run_once(self, now):
        fill_msg = self.broker.submit({"order_id": "o1"})
        selection = self.dashboard.chain_router.fetch(now)
        return {"chain_selection": selection, "fill_status": fill_msg["status"]}


def _worker_extract_targets(app) -> seams.SeamTargets:
    return seams.SeamTargets(
        app=app,
        engine=type("Engine", (), {"tick": lambda self, now: None, "fetch_news": lambda self, now: []})(),
        dashboard=app.dashboard,
        chain_selection_cls=dc.make_dataclass("ChainSelection", [("occ", str)]),
        chain_attempt_cls=dc.make_dataclass("ChainAttempt", [("source", str)]),
        bar_intraday_client=type("Bars", (), {"fetch": lambda self, **kw: []})(),
        bar_daily_client=type("Bars", (), {"closes": lambda self, **kw: []})(),
        quote_client=type("Quote", (), {"fetch": lambda self, **kw: None})(),
        spot_rotation=type("Rotation", (), {"sources": []})(),
        source_health=type("Health", (), {"record_success": lambda self, *a, **kw: None})(),
        set_rates=lambda rate: None,
        broker_cls=type(
            "Broker", (),
            {"submit": lambda self, *a, **kw: None, "cancel": lambda self, *a, **kw: None,
             "get_order": lambda self, *a, **kw: None, "reconcile": lambda self, *a, **kw: None},
        ),
    )


class _FakeBroker:
    def __init__(self, fill_router):
        self._fill_router = fill_router

    def submit(self, order_msg):
        return self._fill_router(order_msg)


def test_run_arm_worker_drives_boot_cycle_fill_result_stop():
    inbox = [
        m.encode_message({"type": "BOOT", "at": _at(6, 0, 16).isoformat(), "env": {}}),
        m.encode_message({"type": "CYCLE", "at": _at(6, 1, 0).isoformat(), "inputs": []}),
        m.encode_message({"type": "FILL", "order_id": "o1", "status": "filled", "fills": []}),
        m.encode_message({"type": "STOP"}),
    ]
    outbox: list[str] = []

    def readline():
        return inbox.pop(0) if inbox else ""

    def build_fn(*, env, broker):
        return _WorkerFakeApp(broker)

    m.run_arm_worker(
        readline=readline,
        write=outbox.append,
        build_fn=build_fn,
        extract_targets=_worker_extract_targets,
        adapters_for=lambda at: seams.RecordedAdapters(),
        broker_factory=_FakeBroker,
    )

    decoded = [m.decode_message(line) for line in outbox]
    kinds = [d["type"] for d in decoded]
    assert kinds == ["READY", "FILL?", "RESULT"]
    result_msg = decoded[-1]
    assert result_msg["result"]["chain_selection"] == "recorded-selection"
    assert result_msg["result"]["fill_status"] == "filled"


def test_run_arm_worker_rejects_a_cycle_before_boot():
    inbox = [m.encode_message({"type": "CYCLE", "at": _at(6, 1, 0).isoformat(), "inputs": []})]

    def readline():
        return inbox.pop(0) if inbox else ""

    with pytest.raises(RuntimeError, match="CYCLE received before BOOT"):
        m.run_arm_worker(
            readline=readline, write=lambda _l: None,
            build_fn=lambda *, env, broker: _WorkerFakeApp(broker),
            extract_targets=_worker_extract_targets,
            adapters_for=lambda at: seams.RecordedAdapters(),
            broker_factory=_FakeBroker,
        )


# ---------------------------------------------------------------------------
# SubprocessArmTransport: one real (but stdlib-only, no tbot) subprocess
# ---------------------------------------------------------------------------


def test_subprocess_arm_transport_round_trips_over_a_real_process():
    echo_script = (
        "import sys\n"
        "for line in sys.stdin:\n"
        "    sys.stdout.write(line)\n"
        "    sys.stdout.flush()\n"
    )
    transport = m.SubprocessArmTransport.spawn(
        [sys.executable, "-c", echo_script], env={}, cwd="."
    )
    try:
        transport.send({"type": "PING"})
        assert transport.recv() == {"type": "PING"}
    finally:
        transport.close()


def test_recv_does_not_deadlock_when_the_arm_writes_a_lot_of_stderr():
    """BLOCKING regression, reproduced against a real subprocess exactly as
    the review found it: an arm's boot path logs to `sys.stderr` on nearly
    every cycle (F7). stderr is a separate OS pipe with a finite kernel
    buffer (commonly ~64KB on macOS/Linux). The old `recv()` only ever read
    stderr *after* `stdout.readline()` returned empty -- i.e. after the
    child had already exited -- so nothing drained that pipe while the
    BOOT/CYCLE/FILL?/STOP exchange was in progress. Once a child's
    cumulative unread stderr output crosses the pipe buffer, its next
    stderr write blocks *before* it ever reaches the code that would echo
    back on stdout, and `recv()` then blocks forever waiting for a line
    that will never arrive -- no exception, no traceback, indistinguishable
    from a merely slow cycle.

    This script writes 200KB to stderr, unread, before touching stdin at
    all -- comfortably larger than any real pipe buffer -- then behaves as
    an ordinary echo transport. If stderr is drained concurrently (this
    module's fix: a background thread started at `spawn()` time), the
    child's stderr write never blocks, it reaches the stdin loop, and
    `recv()` returns promptly. If stderr is drained only in `recv`'s
    failure branch (the reinstated defect), the child never gets past its
    stderr write, `send()`'s line is never echoed, and the `recv()` call
    below hangs until the thread-join timeout expires -- which this test
    reports as a failure rather than hanging the whole suite.
    """
    script = (
        "import sys\n"
        "sys.stderr.write('x' * 200_000)\n"
        "sys.stderr.flush()\n"
        "for line in sys.stdin:\n"
        "    sys.stdout.write(line)\n"
        "    sys.stdout.flush()\n"
    )
    transport = m.SubprocessArmTransport.spawn([sys.executable, "-c", script], env={}, cwd=".")
    outcome: dict[str, object] = {}
    try:
        transport.send({"type": "PING"})

        def _recv() -> None:
            outcome["msg"] = transport.recv()

        recv_thread = threading.Thread(target=_recv, daemon=True)
        recv_thread.start()
        recv_thread.join(timeout=15)

        assert not recv_thread.is_alive(), (
            "recv() deadlocked: the arm's stderr write was never drained "
            "while stdin/stdout was in use"
        )
        assert outcome["msg"] == {"type": "PING"}
    finally:
        transport._proc.kill()
        transport._proc.wait(timeout=5)
