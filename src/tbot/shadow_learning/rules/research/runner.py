"""Run one session's replay and write what it found (LEARNING-LOOP T3.1, T3.4's first piece).

``replay.replay_session`` does the work; this module is the part around it that touches files:

* **Reads** the recorded book and bars (never writes them) and the carry state of the session
  before.
* **Writes** only under ``out_dir``: ``<session>.replay.json`` (the result),
  ``state/<session>.before.json`` (the carry state the session STARTED from),
  ``state/<session>.json`` (the carry state AFTER that session) and ``state.json`` (the latest
  state, written only by a run of the latest session replayed). Each is written through a
  temporary file and a rename.
* **Refuses** to start from 05:45 to 06:15 Eastern (the book files are compacted at the 06:00
  restart).
* **Re-runs are exact.** A re-run of a session loads the state that session itself started from
  (``state/<session>.before.json``, saved by its first run) and the same frozen input, so it
  writes the same rows: nothing in the result is a wall-clock stamp. The result's ``input``
  record names the files and sizes read; if a compaction rewrote the files between two runs that
  record differs while the rows replayed do not (the cutoff, not the file list, makes the rows
  equal). The state of "the session
  before" is NOT used: sessions may have been skipped with ``allow_gap``, and a fresh state read
  in its place would drop the lots carried over the gap (G7 review B2). A re-run with no saved
  before-state is refused, not guessed. A re-run of an old session never moves ``state.json``
  backwards: only a run of the latest session replayed writes it. A first run of a session whose
  state is already past it is refused (``StateError``); ``rerun=True`` says it is on purpose.

Nothing here opens a socket, calls a model or places an order.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import os
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from tbot.shadow_learning.rules import interpret
from tbot.shadow_learning.rules.research import inputs, replay

__all__ = ["RunRefused", "RunResult", "run_replay", "state_path_after", "state_path_before"]


class RunRefused(RuntimeError):
    """The run may not start (forbidden hours, an unreplayable rule)."""


@dataclass(frozen=True)
class RunResult:
    result: replay.SessionResult
    result_path: Path
    state_path: Path
    state_json_written: bool = True
    """False when ``state.json`` was left as it was because a LATER session has been replayed
    since: the re-run of an old session rewrote that session's own files only."""
    later_sessions: tuple[str, ...] = ()
    """The sessions after this one already replayed. After a re-run of an earlier session their
    results and states were made from the earlier run of this one and are not remade here."""


def state_path_after(out_dir: Path, session: dt.date) -> Path:
    return Path(out_dir) / "state" / f"{session.isoformat()}.json"


def state_path_before(out_dir: Path, session: dt.date) -> Path:
    """The carry state ``session`` started from, saved by its first run."""
    return Path(out_dir) / "state" / f"{session.isoformat()}.before.json"


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def run_replay(*, session: dt.date, plans: Sequence[interpret.Plan], book_root: str | Path,
               data_dir: str | Path, out_dir: str | Path, now: dt.datetime,
               params: replay.ReplayParams | None = None, allow_gap: bool = False,
               rerun: bool = False, frozen: inputs.FrozenInput | None = None,
               observer: object | None = None,
               run_out: frozenset[str] = frozenset()) -> RunResult:
    """Freeze ``session``, replay ``plans`` on it, write the result and the new state.

    ``frozen`` is the session's input when the caller froze it already (the nightly freezes once
    to read the session's volatility and close, and must not read the book twice); it must be
    this session's. ``observer`` and ``run_out`` go to :func:`replay.replay_session`."""
    why = inputs.refuse_in_forbidden_hours(now)
    if why is not None:
        raise RunRefused(why)
    if not plans:
        raise RunRefused("no rule was asked")
    out = Path(out_dir)
    params = params or replay.ReplayParams()
    before = state_path_before(out, session)
    if rerun:
        if not before.exists():
            raise RunRefused(
                f"the state before {session} was not saved ({before} is missing): a re-run needs "
                "the run it repeats. Replay the sessions again in order from the last state that "
                "is kept; no state is guessed in its place")
        state = replay.load_state(before)
    else:
        state = replay.load_state(out / "state.json")
    if frozen is None:
        frozen = inputs.freeze_session(book_root=book_root, data_dir=data_dir, session=session)
    elif frozen.session != session:
        raise RunRefused(f"the frozen input is for {frozen.session}, not {session}")
    started_from = copy.deepcopy(state)                   # replay_session updates ``state``
    result = replay.replay_session(frozen, list(plans), state, params=params,
                                   allow_gap=allow_gap, observer=observer, run_out=run_out)
    if not rerun:                                         # a refused or failed run saves nothing
        replay.save_state(started_from, before)
    result_path = out / f"{session.isoformat()}.replay.json"
    _write_text(result_path, json.dumps(result.to_json(), sort_keys=True, indent=1) + "\n")
    after = state_path_after(out, session)
    replay.save_state(state, after)
    latest = replay.load_state(out / "state.json").last_session
    is_latest = latest is None or latest <= session
    if is_latest:
        replay.save_state(state, out / "state.json")
    later = tuple(sorted(
        path.name[: -len(".replay.json")] for path in out.glob("*.replay.json")
        if path.name[: -len(".replay.json")] > session.isoformat()))
    return RunResult(result=result, result_path=result_path, state_path=after,
                     state_json_written=is_latest, later_sessions=later)
