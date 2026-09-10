"""A real bot-shaped process for the instance-lock tests.

The lock's whole subject is what happens between *processes*: a second start, a
``kill -9``, a clean shutdown. None of that can be simulated inside one
interpreter -- an in-process fake would have to fake the one thing being
tested, which is the kernel releasing an ``flock`` when a process dies. So the
tests spawn this.

Protocol, all on stdout and flushed so the parent never has to guess:

* ``HELD <pid>``   -- the lock is mine; I am now waiting on stdin.
* ``LOST <code>``  -- I did not get it; exiting with that code. The code is
  whatever the module decided, never a constant this file chose, so a test can
  tell losing to a healthy bot (0) from a lockfile that could not be opened
  (75) -- those have opposite correct exit statuses and this fixture must not
  flatten them.
* ``RELEASED``     -- released cleanly on the parent's instruction.

The parent sends the line ``release`` to ask for a clean shutdown, or sends
SIGKILL to ask for the other kind.

It puts ``src`` on ``sys.path`` itself rather than being handed a
``PYTHONPATH``. That variable is colon-separated, and this checkout's own
directory name contains a colon (``.../https:/github.com/...``), so a path
passed through the environment arrives at the child cut in half and ``import
tbot`` fails. Computing it from ``__file__`` cannot be split by anything.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from tbot.ops.instance_lock import acquire_for_process


def main() -> int:
    data_dir = sys.argv[1]
    wait_s = float(sys.argv[2]) if len(sys.argv) > 2 else 0.0

    outcome = acquire_for_process(data_dir, wait_s=wait_s)
    if outcome.lock is None:
        print(f"LOST {outcome.exit_code}", flush=True)
        return outcome.exit_code
    lock = outcome.lock

    print(f"HELD {lock.pid}", flush=True)
    for line in sys.stdin:
        if line.strip() == "release":
            lock.release()
            print("RELEASED", flush=True)
            return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
