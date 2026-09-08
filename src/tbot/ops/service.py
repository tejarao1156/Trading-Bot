"""Auto-start on macOS, so a reboot is not an outage.

The supervisor inside the process survives anything the code throws. It cannot
survive the process itself dying: a kill, an out-of-memory, a power cut, a
macOS update that reboots overnight. Something outside the process has to
notice and start it again, and on this machine that is launchd.

``KeepAlive`` is what does the work. With ``SuccessfulExit`` false, launchd
restarts the job whenever it exits non-zero, and with ``RunAtLoad`` it starts
at login without anybody deciding to. ``ThrottleInterval`` stops a job that
fails instantly from spinning.

Deliberately *not* a system daemon. A LaunchAgent runs as the user, needs no
root, and reaches the user's keychain and home directory. A trading bot that
needed sudo to install would be a worse trade than one that stops when the user
logs out.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

__all__ = ["LABEL", "install", "plist_path", "render_plist", "status", "uninstall"]

LABEL = "ai.wybe.tbot"


def plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def render_plist(*, executable: str, working_dir: str, port: int = 8000,
                 log_dir: str | None = None, env: dict | None = None) -> str:
    """The job definition.

    ``KeepAlive`` restarts on any non-zero exit; ``RunAtLoad`` starts it at
    login. Together they mean the operator never has to remember to start it.
    """
    logs = Path(log_dir or (Path(working_dir) / "logs"))
    logs.mkdir(parents=True, exist_ok=True)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>{executable}</string>
    <string>--serve</string>
    <string>--port</string>
    <string>{port}</string>
  </array>
  <key>WorkingDirectory</key><string>{working_dir}</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key>
  <dict><key>SuccessfulExit</key><false/></dict>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>{logs / 'tbot.out.log'}</string>
  <key>StandardErrorPath</key><string>{logs / 'tbot.err.log'}</string>
  <key>ProcessType</key><string>Background</string>
  <key>LowPriorityIO</key><false/>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>{os.environ.get('PATH', '/usr/bin:/bin')}</string>
{_env_entries(env)}  </dict>
</dict>
</plist>
"""


def _env_entries(env: dict | None) -> str:
    """Configuration for the job, since launchd does not read a shell profile.

    The bot reads ``os.environ`` directly and nothing loads a ``.env`` file, so
    a value that is not here does not reach the service. That is easy to forget
    and produces a job that runs with every default while the operator believes
    it is configured.
    """
    if not env:
        return ""
    rows = []
    for key, value in sorted(env.items()):
        safe = str(value).replace("&", "&amp;").replace("<", "&lt;")
        rows.append(f"    <key>{key}</key><string>{safe}</string>")
    return "\n".join(rows) + "\n"


def install(*, port: int = 8000, executable: str | None = None,
            working_dir: str | None = None, env: dict | None = None) -> Path:
    """Write the job and load it. Idempotent: a reinstall replaces the old one."""
    exe = executable or str(Path(sys.argv[0]).resolve())
    cwd = working_dir or str(Path.cwd())
    path = plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_plist(executable=exe, working_dir=cwd, port=port,
                                 env=env))
    subprocess.run(["launchctl", "unload", str(path)],
                   capture_output=True, check=False)
    subprocess.run(["launchctl", "load", "-w", str(path)],
                   capture_output=True, check=False)
    return path


def uninstall() -> bool:
    path = plist_path()
    if not path.exists():
        return False
    subprocess.run(["launchctl", "unload", "-w", str(path)],
                   capture_output=True, check=False)
    path.unlink()
    return True


def status() -> dict:
    """Whether launchd currently holds the job, and its last exit code."""
    path = plist_path()
    if not path.exists():
        return {"installed": False, "loaded": False}
    out = subprocess.run(["launchctl", "list"], capture_output=True,
                         text=True, check=False).stdout
    row = next((ln for ln in out.splitlines() if LABEL in ln), None)
    if row is None:
        return {"installed": True, "loaded": False, "plist": str(path)}
    pid, code, _ = [*row.split(maxsplit=2), "", "", ""][:3]
    return {"installed": True, "loaded": True, "plist": str(path),
            "pid": None if pid == "-" else int(pid),
            "last_exit": int(code) if code.lstrip("-").isdigit() else None}
