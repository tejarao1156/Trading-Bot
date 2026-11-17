"""Run one session's replay and write what it found (LEARNING-LOOP T3.1, T3.4's first piece).

``replay.replay_session`` does the work; this module is the part around it that touches files:

* **Reads** the recorded book and bars (never writes them) and the carry state of the session
  before.
* **Writes** only under ``out_dir``: ``<session>.replay.json`` (the result), ``state/<session>.json``
  (the carry state AFTER that session) and ``state.json`` (the latest state). Each is written
  through a temporary file and a rename.
* **Refuses** to start from 05:45 to 06:15 Eastern (the book files are compacted at the 06:00
  restart).
* **Re-runs are exact.** A re-run of a session loads the state saved after the session before it
  and the same frozen input, so it writes the same bytes: nothing in the result is a wall-clock
  stamp. A first run of a session whose state is already past it is refused (``StateError``);
  ``rerun=True`` says it is on purpose.

Nothing here opens a socket, calls a model or places an order.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from tbot.shadow_learning.rules import interpret
from tbot.shadow_learning.rules.research import inputs, replay

__all__ = ["RunRefused", "RunResult", "run_replay", "state_path_after"]


class RunRefused(RuntimeError):
    """The run may not start (forbidden hours, an unreplayable rule)."""


@dataclass(frozen=True)
class RunResult:
    result: replay.SessionResult
    result_path: Path
    state_path: Path


def state_path_after(out_dir: Path, session: dt.date) -> Path:
    return Path(out_dir) / "state" / f"{session.isoformat()}.json"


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
               rerun: bool = False) -> RunResult:
    """Freeze ``session``, replay ``plans`` on it, write the result and the new state."""
    why = inputs.refuse_in_forbidden_hours(now)
    if why is not None:
        raise RunRefused(why)
    if not plans:
        raise RunRefused("no rule was asked")
    out = Path(out_dir)
    params = params or replay.ReplayParams()
    previous = replay.previous_session(session)
    if rerun:
        prior = state_path_after(out, previous)
        state = replay.load_state(prior) if prior.exists() else replay.CarryState()
    else:
        state = replay.load_state(out / "state.json")
    frozen = inputs.freeze_session(book_root=book_root, data_dir=data_dir, session=session)
    result = replay.replay_session(frozen, list(plans), state, params=params,
                                   allow_gap=allow_gap)
    result_path = out / f"{session.isoformat()}.replay.json"
    _write_text(result_path, json.dumps(result.to_json(), sort_keys=True, indent=1) + "\n")
    after = state_path_after(out, session)
    replay.save_state(state, after)
    replay.save_state(state, out / "state.json")
    return RunResult(result=result, result_path=result_path, state_path=after)
