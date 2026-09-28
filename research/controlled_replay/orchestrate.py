"""Group G4 (§8) of docs/audit/DESIGN-controlled-replay.md: exports, the
harness venv, the arm process, and the paired boot/cycle schedule.

This is the "processes" half of build-plan group G4 (`orchestrate.py`):

  §2 H1, H7   exporting one `src` tree per distinct SHA, and the harness venv
  §4.1        the paired boot schedule: NEW runs at exactly OLD's restarts
  §4.3        the `BOOT`/`CYCLE`/`FILL?`/`STOP` pipe protocol
  §5          one shared `FillOracle`, answered from the orchestrator, never
              from inside an arm (H8)

Every git/subprocess/filesystem action here takes an injectable `run`
callable (default `subprocess.run`), the same pattern `isolation.py`'s
network guard and `compare.py`'s `make_git_log_search` already use, so this
module's own tests never shell out to a real `git`, build a real venv, or
spawn a real interpreter -- they exercise the wiring and the isolation
ordering, which is what a mistake here actually breaks.

Like every other module in this package, this file never imports `tbot`
(design §8 "Layout").
"""

from __future__ import annotations

import collections
import datetime as dt
import json
import subprocess
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from research.controlled_replay import isolation, seams
from research.controlled_replay.fill_oracle import (
    FillDecision,
    FillOracle,
    FillStatus,
    ReplayFill,
    ReplayLeg,
    ReplayOrder,
    Side,
)

__all__ = [
    "ArmProcessClient",
    "ArmTransport",
    "FillRequestUnanswered",
    "GitRunner",
    "ScheduleMismatch",
    "Segment",
    "SessionSchedule",
    "SubprocessArmTransport",
    "assert_schedules_share_boot_instants",
    "build_harness_venv",
    "build_shared_fill_router",
    "decode_message",
    "dedupe_exports",
    "drive_segment",
    "encode_message",
    "export_source_tree",
    "extract_targets_from_app",
    "fill_decision_to_message",
    "message_to_order",
    "new_arm_schedule_matching",
    "order_to_message",
    "requirements_free_of_tbot",
    "run_arm_worker",
    "tree_identity",
    "write_message",
]

GitRunner = Callable[[Sequence[str]], Any]


def _default_run(args: Sequence[str], **kwargs: Any) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, check=True, **kwargs)


def _stdout_bytes(result: Any) -> bytes:
    out = getattr(result, "stdout", result)
    if isinstance(out, str):
        return out.encode()
    return out


# ---------------------------------------------------------------------------
# §2 H1 / F11: exporting one `src` tree per distinct SHA
# ---------------------------------------------------------------------------


def tree_identity(sha: str, *, repo_root: Path, run: GitRunner = _default_run) -> str:
    """F11: "The export records `git rev-parse <sha>:src` as its identity."

    Two SHAs whose `src` tree hashes to the same value share one export
    (F11: "SHAs with identical src share one export... 93f7ddf through
    09cae47 equal 6c82df1"); this is the identity `dedupe_exports` groups
    on.
    """
    result = run(["git", "-C", str(repo_root), "rev-parse", f"{sha}:src"])
    text = _stdout_bytes(result).decode().strip()
    if not text:
        raise ValueError(f"tree_identity: git rev-parse returned nothing for {sha}:src")
    return text


def dedupe_exports(
    shas: Sequence[str],
    *,
    repo_root: Path,
    run: GitRunner = _default_run,
    identity_of: Callable[..., str] = tree_identity,
) -> dict[str, str]:
    """F11: SHAs sharing one `src` tree share one export.

    Returns `{sha: canonical_sha}`, where `canonical_sha` is the *first*
    (input-order) SHA carrying that tree identity. A caller exports only
    the canonical SHAs and points every other SHA in the map at that
    export -- never exporting (and never building a seam probe or an
    adapter-table row for) the same tree twice, which would double-count
    it against acceptance criterion 2's "12 distinct `src` trees" and, more
    importantly, risks two on-disk exports of the same code silently
    drifting (a second `git archive` racing a concurrent commit is not
    impossible, just improbable -- avoiding it entirely is cheaper than
    trusting it never happens).
    """
    canonical_by_identity: dict[str, str] = {}
    mapping: dict[str, str] = {}
    for sha in shas:
        identity = identity_of(sha, repo_root=repo_root, run=run)
        canonical = canonical_by_identity.setdefault(identity, sha)
        mapping[sha] = canonical
    return mapping


def export_source_tree(
    sha: str, dest: Path, *, repo_root: Path, run: GitRunner = _default_run
) -> Path:
    """H1: "Arm worktrees live OUTSIDE the repo... made with `git archive
    <sha> | tar -x`."

    The H1 guard (`isolation.assert_export_outside_repo`) runs **before**
    a single `git` or `tar` command is issued -- reversing that order (act
    first, check second) is exactly the ordering mistake this function
    exists to rule out: a `run` that already wrote into a forbidden
    destination cannot be un-run by a check that fires afterward.
    `test_export_source_tree_ran_git_before_checking_the_destination` is
    the regression guard.
    """
    isolation.assert_export_outside_repo(dest, repo_root)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    archive = run(["git", "-C", str(repo_root), "archive", "--format=tar", sha])
    run(["tar", "-x", "-C", str(dest)], input=_stdout_bytes(archive))
    return dest


def requirements_free_of_tbot(requirements: Sequence[str]) -> None:
    """H7: "the harness builds its own venv... with **no** `tbot`
    installed." A requirements list naming `tbot` itself, an editable
    install of this repo (`-e .`), or a local path into this checkout's
    `src/` would pin the harness venv -- the venv the *orchestrator*
    itself runs in, never an arm -- to one arm's code, defeating the whole
    point of H7 (F12: "any interpreter using [the repo's `.venv`] imports
    HEAD whatever `PYTHONPATH` says"). Raises rather than silently
    filtering the offending entry, because a caller who put it there meant
    to; the fix belongs in the requirements list, not in this function.
    """
    offenders = [
        req
        for req in requirements
        if "tbot" in req.lower() or req.strip() in (".", "-e .", "-e.")
    ]
    if offenders:
        raise ValueError(
            "H7: harness venv requirements must never install tbot itself "
            f"(the harness venv is shared by the orchestrator, not pinned to "
            f"either arm): {offenders!r}"
        )


def build_harness_venv(
    venv_dir: Path,
    *,
    requirements: Sequence[str],
    python: str,
    run: GitRunner = _default_run,
) -> Path:
    """H7: "The harness builds its own venv in scratch... with no `tbot`
    installed."

    `requirements_free_of_tbot` is checked before anything is run, for the
    same fail-closed-ordering reason `export_source_tree` checks H1 first.
    """
    requirements_free_of_tbot(requirements)
    venv_dir = Path(venv_dir)
    run([python, "-m", "venv", str(venv_dir)])
    if requirements:
        pip = str(venv_dir / "bin" / "pip")
        run([pip, "install", "--quiet", *requirements])
    return venv_dir


# ---------------------------------------------------------------------------
# §4.1: the paired boot/cycle schedule
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Segment:
    """One boot-to-restart (or boot-to-16:15) run of one arm (§4.1)."""

    sha: str
    boot_at: dt.datetime
    cycles: tuple[dt.datetime, ...]

    def __post_init__(self) -> None:
        isolation.assert_replay_instant(self.boot_at)
        for c in self.cycles:
            isolation.assert_replay_instant(c)
        if any(c < self.boot_at for c in self.cycles):
            raise ValueError(
                f"Segment: a cycle stamp precedes its own boot instant {self.boot_at!r}"
            )


@dataclass(frozen=True, slots=True)
class SessionSchedule:
    """One session's ordered segments for one arm."""

    segments: tuple[Segment, ...]

    def boot_instants(self) -> tuple[dt.datetime, ...]:
        return tuple(s.boot_at for s in self.segments)

    def all_cycles(self) -> tuple[dt.datetime, ...]:
        return tuple(c for s in self.segments for c in s.cycles)


class ScheduleMismatch(RuntimeError):
    """§4.1: "Restarts are held equal in both arms... holding them fixed is
    what makes the comparison controlled." Raised when OLD's and NEW's
    schedules disagree on boot or cycle instants -- the exact mistake
    `test_a_boot_restart_schedule_differed_between_the_two_arms` guards
    against.
    """


def new_arm_schedule_matching(old: SessionSchedule, new_sha: str) -> SessionSchedule:
    """§4.1: "NEW = `20b69fe`, with the same boot schedule." Every OLD
    segment's boot instant and cycle stamps are kept exactly; only `sha`
    changes.
    """
    return SessionSchedule(
        segments=tuple(
            Segment(sha=new_sha, boot_at=s.boot_at, cycles=s.cycles) for s in old.segments
        )
    )


def assert_schedules_share_boot_instants(old: SessionSchedule, new: SessionSchedule) -> None:
    """§4.1's invariant, checked rather than assumed: two schedules built
    for "the same session" must carry identical boot and cycle instants,
    whatever their SHAs. A mismatch here means the comparison is no longer
    controlled -- restarts are supposed to be part of the held-fixed
    environment, not a second experimental variable alongside the code.
    """
    if old.boot_instants() != new.boot_instants():
        raise ScheduleMismatch(
            f"§4.1: OLD boot instants {old.boot_instants()!r} != "
            f"NEW boot instants {new.boot_instants()!r}"
        )
    if old.all_cycles() != new.all_cycles():
        raise ScheduleMismatch("§4.1: OLD and NEW were given different cycle stamps")


# ---------------------------------------------------------------------------
# §4.3: the BOOT / CYCLE / FILL? / STOP pipe protocol
# ---------------------------------------------------------------------------


def encode_message(msg: Mapping[str, Any]) -> str:
    """One JSON-lines wire message (§4.3), as a `str` ending in `\\n`.

    Pipes in this design run in text mode on both ends (`subprocess.Popen(
    ..., text=True)`), so a single string type -- never bytes on one side
    and text on the other -- is what keeps `write_message`/`decode_message`
    usable identically for a real subprocess and for an in-memory fake
    (`io.StringIO`).
    """
    return json.dumps(msg, default=str) + "\n"


def decode_message(line: bytes | str) -> dict[str, Any]:
    if isinstance(line, bytes):
        line = line.decode()
    if not line.strip():
        raise ValueError("decode_message: empty line (the other side closed the pipe?)")
    return json.loads(line)


def write_message(write: Callable[[str], None], msg: Mapping[str, Any]) -> None:
    write(encode_message(msg))


class ArmTransport(Protocol):
    """One arm process's side of the pipe, from the orchestrator's view.

    A real implementation wraps a `subprocess.Popen`'s stdin/stdout; tests
    use a small fake that plays back a scripted arm (exactly as `arm_
    runner.py`'s own tests use a fake `app` instead of a real `tbot`
    export -- see that module's docstring for why).
    """

    def send(self, msg: Mapping[str, Any]) -> None: ...

    def recv(self) -> dict[str, Any]: ...


class FillRequestUnanswered(RuntimeError):
    """An arm's `FILL?` message reached the end of a segment with no
    matching `RESULT` -- the protocol was left mid-exchange, which must
    never pass silently as "the segment finished"."""


def order_to_message(order: ReplayOrder) -> dict[str, Any]:
    """One `ReplayOrder` as a JSON-lines `FILL?` payload (§4.3)."""
    return {
        "order_id": order.order_id,
        "legs": [
            {"occ_symbol": leg.occ_symbol, "side": leg.side.value, "ratio": leg.ratio}
            for leg in order.legs
        ],
        "quantity": order.quantity,
        "limit_price": order.limit_price,
        "decided_at": order.decided_at.isoformat(),
        "decision_source": order.decision_source,
    }


def message_to_order(msg: Mapping[str, Any]) -> ReplayOrder:
    return ReplayOrder(
        order_id=msg["order_id"],
        legs=[
            ReplayLeg(
                occ_symbol=leg["occ_symbol"],
                side=Side(leg["side"]),
                ratio=int(leg.get("ratio", 1)),
            )
            for leg in msg["legs"]
        ],
        quantity=int(msg["quantity"]),
        limit_price=float(msg["limit_price"]),
        decided_at=dt.datetime.fromisoformat(msg["decided_at"]),
        decision_source=msg.get("decision_source"),
    )


def fill_decision_to_message(decision: FillDecision) -> dict[str, Any]:
    """One `FillDecision` as a JSON-lines `FILL` reply (§4.3)."""
    return {
        "order_id": decision.order_id,
        "status": decision.status.value,
        "reason": decision.reason,
        "fills": [
            {
                "occ_symbol": f.occ_symbol,
                "quantity": f.quantity,
                "price": f.price,
                "fees": f.fees,
                "filled_at": f.filled_at.isoformat(),
                "spread_at_fill": f.spread_at_fill,
                "tier": f.tier,
                "fill_source": f.fill_source,
                "decision_source": f.decision_source,
                "delay_assumption_s": f.delay_assumption_s,
                "oracle_hash": f.oracle_hash,
                "mixed_sources": f.mixed_sources,
            }
            for f in decision.fills
        ],
    }


def message_to_fill_decision(msg: Mapping[str, Any]) -> FillDecision:
    return FillDecision(
        order_id=msg["order_id"],
        status=FillStatus(msg["status"]),
        reason=msg.get("reason"),
        fills=[
            ReplayFill(
                occ_symbol=f["occ_symbol"],
                quantity=int(f["quantity"]),
                price=float(f["price"]),
                fees=float(f["fees"]),
                filled_at=dt.datetime.fromisoformat(f["filled_at"]),
                spread_at_fill=f.get("spread_at_fill"),
                tier=f["tier"],
                fill_source=f["fill_source"],
                decision_source=f.get("decision_source"),
                delay_assumption_s=float(f["delay_assumption_s"]),
                oracle_hash=f["oracle_hash"],
                mixed_sources=bool(f.get("mixed_sources", False)),
            )
            for f in msg.get("fills", ())
        ],
    )


def build_shared_fill_router(
    config: Any = None,
    *,
    market: dict[str, list[Any]] | None = None,
) -> tuple[FillOracle, Callable[[Mapping[str, Any]], dict[str, Any]]]:
    """§5: "One `FillOracle` in the orchestrator, one configuration, one
    hash, used by both arms."

    Returns the oracle *and* a message-in/message-out router closed over
    that one instance, so a caller cannot accidentally build two oracles
    (one per arm) by calling this twice with configs that happen to
    compare equal but are two different objects --
    `test_the_orchestrator_built_two_fill_oracles_for_one_session` is the
    regression guard: it drives both arms' segments through the *same*
    returned router and checks every fill's `oracle_hash` matches.

    `market` is the recorded book the oracle prices fills against -- the
    one piece of data an arm process must never hold (H8); it lives only
    here, in the orchestrator. A caller mutates the same dict in place as
    each session's recorded rows become known, rather than rebuilding the
    router per cycle.
    """
    oracle = FillOracle(config)
    mkt = market if market is not None else {}

    def _route(order_msg: Mapping[str, Any]) -> dict[str, Any]:
        order = message_to_order(order_msg)
        decision = oracle.decide(order, mkt)
        return fill_decision_to_message(decision)

    return oracle, _route


def drive_segment(
    transport: ArmTransport,
    segment: Segment,
    *,
    env: Mapping[str, str],
    inputs_by_cycle: Mapping[dt.datetime, Sequence[Mapping[str, Any]]],
    fill_router: Callable[[Mapping[str, Any]], Mapping[str, Any]],
    max_fill_exchanges_per_cycle: int = 64,
) -> list[dict[str, Any]]:
    """Drive one arm process through one segment: `BOOT`, then `CYCLE` for
    every instant in `segment.cycles`, answering any embedded `FILL?`
    request from inside that cycle via `fill_router`, then `STOP`.

    **H8 at the wire boundary.** Every `inputs_by_cycle[at]` sequence is
    checked with `isolation.assert_no_future_data(items, at)` *before* the
    `CYCLE` message is sent -- not after, and not only inside the arm
    process (`arm_runner.ArmRunner.run_cycle` already does its own H8
    check for the in-process driver; this is the same rule enforced again
    at the point where data actually crosses into a separate OS process,
    which is what "process" means in this module's own name). Only the
    orchestrator ever holds data stamped after an arm's own clock (§2 H8);
    a parent that forwarded such an item across the pipe would have
    handed exactly that byte to the arm, whatever the arm-side guard then
    does with it.

    **Closes the transport after `STOP`, if it has a `close`.** A real
    `SubprocessArmTransport` wraps a live OS process holding three open
    pipe file descriptors; leaving `.close()` uncalled after every segment
    never waits on or reaps that process, so a multi-segment session (the
    design's own §4.1 boot schedule runs up to 13 segments per session
    across 5 sessions x 2 arms -- 100+ subprocesses in one harness run)
    leaks a process-table entry and three file descriptors per segment,
    eventually exhausting the orchestrator's descriptor limit or the OS
    process table partway through an unrelated later segment
    (`test_drive_segment_closes_the_transport_after_stop` is the guard).
    `close` is looked up with `getattr`, not required by the `ArmTransport`
    `Protocol`, because the in-memory fakes this module's own tests use
    have nothing to close.
    """
    transport.send({"type": "BOOT", "at": segment.boot_at.isoformat(), "env": dict(env)})
    ready = transport.recv()
    if ready.get("type") != "READY":
        raise RuntimeError(f"drive_segment: expected READY, got {ready!r}")

    results: list[dict[str, Any]] = []
    for at in segment.cycles:
        inputs = inputs_by_cycle.get(at, ())
        isolation.assert_no_future_data(inputs, at)
        transport.send({"type": "CYCLE", "at": at.isoformat(), "inputs": list(inputs)})

        for _ in range(max_fill_exchanges_per_cycle):
            reply = transport.recv()
            kind = reply.get("type")
            if kind == "FILL?":
                fill_reply = fill_router(reply["order"])
                transport.send({"type": "FILL", **dict(fill_reply)})
                continue
            if kind == "RESULT":
                results.append(reply)
                break
            raise RuntimeError(f"drive_segment: unexpected message {reply!r}")
        else:
            raise FillRequestUnanswered(
                f"drive_segment: cycle at {at.isoformat()} exchanged "
                f"{max_fill_exchanges_per_cycle} FILL? messages with no RESULT"
            )

    transport.send({"type": "STOP"})
    close = getattr(transport, "close", None)
    if close is not None:
        close()
    return results


@dataclass
class ArmProcessClient:
    """A thin, stateful wrapper around `drive_segment` for callers that
    want to drive several segments of one arm's schedule in turn, sharing
    one `fill_router` across all of them (§5: one oracle for the whole
    session, not one per segment).
    """

    transport_factory: Callable[[Segment], ArmTransport]
    fill_router: Callable[[Mapping[str, Any]], Mapping[str, Any]]
    env: Mapping[str, str] = field(default_factory=dict)
    results: list[dict[str, Any]] = field(default_factory=list, init=False)

    def run_schedule(
        self,
        schedule: SessionSchedule,
        inputs_by_cycle: Mapping[dt.datetime, Sequence[Mapping[str, Any]]],
    ) -> list[dict[str, Any]]:
        for segment in schedule.segments:
            transport = self.transport_factory(segment)
            self.results.extend(
                drive_segment(
                    transport,
                    segment,
                    env=self.env,
                    inputs_by_cycle=inputs_by_cycle,
                    fill_router=self.fill_router,
                )
            )
        return self.results


def extract_targets_from_app(
    app: Any,
    *,
    bar_intraday_client: Any = None,
    bar_daily_client: Any = None,
    quote_client: Any = None,
    chain_selection_cls: type | None = None,
    chain_attempt_cls: type | None = None,
    source_health: Any = None,
    set_rates: Callable[..., Any] | None = None,
    broker_cls: type | None = None,
) -> seams.SeamTargets:
    """Build one arm's `seams.SeamTargets` from its already-built `app`,
    plus the per-SHA classes/callables the arm's boot sequence already
    imported on that arm's own `sys.path` (H7).

    Only `app`, `app.dashboard`, `app.engine`, `dashboard.chain_router` and
    `dashboard.spot_rotation` are read off `app` itself here -- confirmed,
    by reading `src/tbot/app.py` at HEAD, to be real reachable instance
    attributes (`dashboard.chain_router = chain_router`,
    `dashboard.spot_rotation = spot_rotation`), unlike the bar and quote
    clients. Those are local variables inside `build()`, captured only as
    bound closures on `Engine`'s own callable fields (F11: "the Engine
    callable fields") -- there is no reachable instance to introspect for
    them, which matches design §3.3's own wording precisely: "replaced ON
    THE ARM'S CLASSES", not on an instance. So `bar_intraday_client` /
    `bar_daily_client` / `quote_client` here are expected to be the
    **classes** themselves (e.g. `tbot.data.bars.StockAnalysisIntradayClient`),
    imported by the caller from that arm's own tree; `seams.install_seams`
    patching `cls.fetch = adapter` then reaches every instance already
    holding a bound method of that class, including the one Engine's own
    closure captured, with no need to ever locate that instance.

    This function never imports `tbot` itself (this package's own rule);
    every per-SHA class or callable above is handed in by the caller.

    **Not verified against a real, live `tbot.app.build()` output** --
    only against the fake `app`-shaped objects this package's tests build
    (the same convention `arm_runner.py` and `seams.py` already use, per
    their own docstrings). `source_health` in particular is inferred from
    `self.registry` in `app.py`, which may hold one `SourceHealth` per
    source name rather than the single object `seams.SeamTargets.source_
    health` expects; reconciling that is left to whoever performs the
    first real end-to-end run (design acceptance criterion 2).
    """
    dashboard = getattr(app, "dashboard", None)
    engine = getattr(app, "engine", None)
    return seams.SeamTargets(
        app=app,
        engine=engine,
        dashboard=dashboard,
        chain_selection_cls=chain_selection_cls,
        chain_attempt_cls=chain_attempt_cls,
        bar_intraday_client=bar_intraday_client,
        bar_daily_client=bar_daily_client,
        quote_client=quote_client,
        spot_rotation=getattr(dashboard, "spot_rotation", None) if dashboard is not None else None,
        source_health=source_health,
        set_rates=set_rates,
        broker_cls=broker_cls,
    )


# ---------------------------------------------------------------------------
# The arm-process main loop (§4.3), and its real subprocess transport
# ---------------------------------------------------------------------------


def run_arm_worker(
    *,
    readline: Callable[[], str],
    write: Callable[[str], None],
    build_fn: Callable[..., Any],
    extract_targets: Callable[[Any], seams.SeamTargets],
    adapters_for: Callable[[dt.datetime], Any],
    broker_factory: Callable[[Callable[[Mapping[str, Any]], dict[str, Any]]], Any],
) -> None:
    """The arm-process side of §4.3's protocol: `BOOT` -> `READY`, then
    `CYCLE` -> (any number of `FILL?`/`FILL` exchanges) -> `RESULT`, until
    `STOP` or the pipe closes.

    Takes plain `readline`/`write` callables rather than a bound file
    object, so a test can drive this with an in-memory fake instead of a
    real OS pipe -- exactly the discipline `arm_runner.py`'s own docstring
    explains for why *it* is directly callable rather than requiring a
    real subprocess to test (`ArmRunner.boot`/`run_cycle` are what this
    function calls underneath). `broker_factory` builds this segment's
    `ReplayBroker` from a fill router that speaks the wire protocol
    directly -- writing `FILL?` and blocking on `readline()` for the
    matching `FILL` -- so an order submitted deep inside `app.run_once`
    still resolves synchronously, one line at a time, with no thread and
    no queue.
    """
    from research.controlled_replay import arm_runner  # local: avoids a cycle at import time

    runner: arm_runner.ArmRunner | None = None
    while True:
        line = readline()
        if not line:
            return
        msg = decode_message(line)
        kind = msg.get("type")

        if kind == "BOOT":
            at = dt.datetime.fromisoformat(msg["at"])

            def _fill_router(order_msg: Mapping[str, Any]) -> dict[str, Any]:
                write_message(write, {"type": "FILL?", "order": order_msg})
                return decode_message(readline())

            broker = broker_factory(_fill_router)
            runner = arm_runner.ArmRunner.boot(
                at=at,
                env=msg.get("env", {}),
                build_fn=build_fn,
                broker=broker,
                extract_targets=extract_targets,
                adapters=adapters_for(at),
            )
            write_message(write, {"type": "READY", "probe": {}})

        elif kind == "CYCLE":
            if runner is None:
                raise RuntimeError("run_arm_worker: CYCLE received before BOOT")
            at = dt.datetime.fromisoformat(msg["at"])
            outcome = runner.run_cycle(at, msg.get("inputs", ()))
            write_message(
                write,
                {
                    "type": "RESULT",
                    "at": at.isoformat(),
                    "monotonic_elapsed_s": outcome.monotonic_elapsed_s,
                    "sleep_count": outcome.sleep_count,
                    "sleep_total_s": outcome.sleep_total_s,
                    "result": _best_effort_jsonable(outcome.result),
                },
            )

        elif kind == "STOP":
            return

        else:
            raise RuntimeError(f"run_arm_worker: unexpected message {msg!r}")


def _best_effort_jsonable(value: Any) -> Any:
    """The arm's own `run_once` return shape is inherently SHA-specific
    (unlike everything else in this module, it is never handed in as a
    contract) -- this is a best-effort fallback, not a claim of fidelity.
    A dataclass becomes its field dict, an object with `__dict__` becomes
    that dict, and anything else becomes its `repr`, so a report can always
    show *something* rather than the worker crashing on an unfamiliar
    return type mid-segment.
    """
    import dataclasses

    if value is None or isinstance(value, (str, int, float, bool, list, dict)):
        return value
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _best_effort_jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if hasattr(value, "__dict__"):
        return {k: _best_effort_jsonable(v) for k, v in vars(value).items()}
    return repr(value)


class SubprocessArmTransport:
    """The real `ArmTransport`: a live `subprocess.Popen`'s stdin/stdout,
    line by line, text mode on both ends (matches `encode_message`'s own
    docstring). Every isolation guard (H1-H9) belongs to how the caller
    builds `popen_args` and `env` -- this class only speaks the wire
    protocol over whatever process it is given.

    **stderr is drained continuously by a background thread, from the
    moment the process is spawned, never read only inside `recv`'s failure
    branch.** An arm process's stderr is a separate OS pipe with a finite
    kernel buffer (commonly ~64KB on macOS/Linux). The arm's own boot path
    configures Python's default `logging.StreamHandler`, which targets
    `sys.stderr` (`tbot.app.configure_logging` -> `logging.basicConfig()`
    with no `stream=`), and design fact F7 records a real RTH session
    logging a summary/spot/health line on nearly every one of ~385-389
    cycles. Reading stderr only after `stdout.readline()` returns empty
    (the previous behaviour here) means nothing ever drains that pipe
    while the BOOT/CYCLE/FILL?/STOP exchange is in progress: once the
    arm's cumulative unread stderr output crosses the OS pipe buffer size
    -- which an ordinary multi-hundred-cycle session crosses well before
    it ends -- the arm blocks on its next stderr write, and `recv()` blocks
    forever waiting for a `RESULT` that will never arrive, with no
    exception, no traceback, and no way to tell it apart from a slow
    cycle. `test_recv_does_not_deadlock_when_the_arm_writes_a_lot_of_
    stderr` reproduces this directly against a real subprocess that writes
    a stderr volume larger than a typical pipe buffer between two stdout
    lines.

    The drained lines are kept, bounded, so a `recv()` failure can still
    report the arm's last diagnostic output -- draining stderr must never
    mean discarding it.
    """

    _STDERR_TAIL_LINES = 200

    def __init__(self, proc: subprocess.Popen[str]):
        self._proc = proc
        self._stderr_tail: collections.deque[str] = collections.deque(
            maxlen=self._STDERR_TAIL_LINES
        )
        self._stderr_thread: threading.Thread | None = None
        if proc.stderr is not None:
            self._stderr_thread = threading.Thread(
                target=self._drain_stderr, name="arm-stderr-drain", daemon=True
            )
            self._stderr_thread.start()

    def _drain_stderr(self) -> None:
        assert self._proc.stderr is not None
        try:
            for line in self._proc.stderr:
                self._stderr_tail.append(line)
        except ValueError:
            pass  # the pipe was closed under us (process exited); nothing left to drain

    @classmethod
    def spawn(
        cls,
        args: Sequence[str],
        *,
        env: Mapping[str, str],
        cwd: Path,
    ) -> SubprocessArmTransport:
        proc = subprocess.Popen(
            list(args),
            cwd=str(cwd),
            env=dict(env),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        return cls(proc)

    def send(self, msg: Mapping[str, Any]) -> None:
        assert self._proc.stdin is not None
        self._proc.stdin.write(encode_message(msg))
        self._proc.stdin.flush()

    def recv(self) -> dict[str, Any]:
        assert self._proc.stdout is not None
        line = self._proc.stdout.readline()
        if not line:
            stderr = "".join(self._stderr_tail)
            raise RuntimeError(
                f"SubprocessArmTransport: arm process closed its pipe unexpectedly; "
                f"stderr (last {self._STDERR_TAIL_LINES} lines): {stderr}"
            )
        return decode_message(line)

    def close(self) -> None:
        if self._proc.stdin is not None:
            self._proc.stdin.close()
        self._proc.wait(timeout=30)
        if self._stderr_thread is not None:
            self._stderr_thread.join(timeout=5)


def iter_paired_cycles(
    old_results: Sequence[Mapping[str, Any]], new_results: Sequence[Mapping[str, Any]]
) -> Iterator[tuple[Mapping[str, Any], Mapping[str, Any]]]:
    """§6.3: "Cycles are paired by stamp." Yields `(old, new)` for every
    `at` both arms produced a result for, in stamp order; a stamp only one
    side has is skipped here (nothing to pair it against)."""
    new_by_at = {c["at"]: c for c in new_results}
    for old in sorted(old_results, key=lambda c: c["at"]):
        new = new_by_at.get(old["at"])
        if new is not None:
            yield old, new
