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

import logging
import os
import subprocess
import sys
from pathlib import Path

log = logging.getLogger(__name__)

__all__ = ["LABEL", "ServiceUnsupported", "install", "plist_path",
           "render_plist", "status", "uninstall"]

LABEL = "ai.wybe.tbot"

PLIST_MODE = 0o600
"""The job definition holds credentials, so only its owner may read it.

launchd reads no shell profile, so `--install-service` copies every TBOT_,
ALPACA_, OPENROUTER_ and SUPABASE_ variable into ``EnvironmentVariables`` --
the Alpaca secret, the OpenRouter key and the Supabase password among them.
``Path.write_text`` creates at 0644, so those sat readable by every account on
the machine. `config_table.NEVER_SHARED` already states the rule for the same
secrets: "they belong in .env at mode 600, never in a table that anyone with
read access can select from."
"""


class ServiceUnsupported(RuntimeError):
    """Auto-start was asked for on a machine that has no launchd.

    Raised in place of the ``FileNotFoundError: 'launchctl'`` that came out of
    ``subprocess.run`` on Linux, which named a missing binary rather than the
    decision the operator has to make.
    """


def _has_launchd() -> bool:
    return sys.platform == "darwin"


def plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def _launchctl(*args: str) -> bool:
    """Run one launchctl command. Reports failure, never raises.

    A macOS that is stripped or sandboxed can lack the binary while still having
    ``~/Library/LaunchAgents``, and the plist is the durable half of an install:
    an operator can load it by hand, but only if it was written.
    """
    try:
        subprocess.run(["launchctl", *args], capture_output=True, check=False)
        return True
    except FileNotFoundError:
        log.warning("launchctl is not on this machine; the job definition was "
                    "written but not loaded")
        return False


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
    """Write the job and load it. Idempotent: a reinstall replaces the old one.

    Nothing is written where it could never be loaded: on a machine with no
    launchd this refuses before creating a ``~/Library/LaunchAgents`` that means
    nothing there.
    """
    if not _has_launchd():
        raise ServiceUnsupported(
            f"auto-start here is launchd, which is macOS only; this is "
            f"{sys.platform}. Run the bot under systemd or another process "
            f"supervisor instead.")
    exe = executable or str(Path(sys.argv[0]).resolve())
    cwd = working_dir or str(Path.cwd())
    path = plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    body = render_plist(executable=exe, working_dir=cwd, port=port, env=env)
    # Created 0600 rather than written and then chmod'd: between the two there
    # is a moment when the secrets are on disk and world-readable, and a
    # reinstall over a plist an earlier version left at 0644 keeps the old mode
    # unless it is set explicitly.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, PLIST_MODE)
    with os.fdopen(fd, "w") as fh:
        fh.write(body)
    os.chmod(path, PLIST_MODE)
    _launchctl("unload", str(path))
    _launchctl("load", "-w", str(path))
    return path


def uninstall() -> bool:
    path = plist_path()
    if not path.exists():
        return False
    _launchctl("unload", "-w", str(path))
    path.unlink()
    return True


def status() -> dict:
    """Whether launchd currently holds the job, and its last exit code.

    Read-only, and called by ``--service-status``, so it reports what it cannot
    know rather than raising it.
    """
    if not _has_launchd():
        return {"installed": False, "loaded": False, "supported": False,
                "reason": f"launchd is macOS only; this is {sys.platform}"}
    path = plist_path()
    if not path.exists():
        return {"installed": False, "loaded": False}
    try:
        out = subprocess.run(["launchctl", "list"], capture_output=True,
                             text=True, check=False).stdout
    except FileNotFoundError:
        return {"installed": True, "loaded": False, "plist": str(path),
                "reason": "launchctl is not on this machine"}
    row = next((ln for ln in out.splitlines() if LABEL in ln), None)
    if row is None:
        return {"installed": True, "loaded": False, "plist": str(path)}
    pid, code, _ = [*row.split(maxsplit=2), "", "", ""][:3]
    return {"installed": True, "loaded": True, "plist": str(path),
            "pid": None if pid == "-" else int(pid),
            "last_exit": int(code) if code.lstrip("-").isdigit() else None}
