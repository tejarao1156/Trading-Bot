"""The auto-restart job: installed means loaded, and status means this job.

Three ways `ops/service.py` told the operator something launchd did not agree
with. Each test is named after the mistake. None of them runs the real
launchctl: `subprocess.run` is replaced, and HOME is a temporary directory,
because the live bot on this machine is itself a launchd job.
"""
import plistlib
import subprocess

import pytest

from tbot.ops import service


@pytest.fixture()
def launchd(tmp_path, monkeypatch):
    """A HOME of our own and a scripted launchctl.

    ``answers`` maps the launchctl verb to (returncode, stdout, stderr).
    ``ran`` records every argv, so a test can prove nothing reached a real
    launchd.
    """
    monkeypatch.setattr(service.Path, "home", staticmethod(lambda: tmp_path))
    monkeypatch.setattr(service.sys, "platform", "darwin")
    answers: dict[str, tuple[int, str, str]] = {}
    ran: list[list[str]] = []

    def fake_run(argv, **_kw):
        ran.append(list(argv))
        rc, out, err = answers.get(argv[1], (0, "", ""))
        return subprocess.CompletedProcess(argv, rc, out, err)

    monkeypatch.setattr(subprocess, "run", fake_run)
    return answers, ran


def _install():
    return service.install(port=8787, executable="/usr/bin/tbot",
                           working_dir="/tmp/wd")


# ------------------------------------------------ install said installed anyway
def test_install_said_installed_while_launchctl_load_had_failed(launchd):
    """`_launchctl` ran with check=False, threw the result away and returned
    True, and `install` ignored even that. So `tbot --install-service` printed
    "installed ... restarts after any crash" when launchd had not loaded the
    job, and nothing would restart the bot after a crash or a reboot.

    Legacy `launchctl load` often exits 0 on failure and says so only on
    stderr, so both are read. The plist stays written: it is the durable half,
    and the operator can load it by hand once the cause is fixed.
    """
    answers, _ran = launchd
    answers["load"] = (0, "", "Load failed: 5: Input/output error\n")
    with pytest.raises(service.ServiceLoadFailed) as exc:
        _install()
    assert "Load failed: 5" in str(exc.value), "the cause reaches the operator"
    assert str(service.plist_path()) in str(exc.value)
    assert service.plist_path().exists(), "the job definition is kept"


def test_install_said_installed_while_launchctl_load_exited_non_zero(launchd):
    """The exit status on its own decides, even when launchctl prints nothing.

    The output here deliberately says nothing -- no "failed" to find -- so only
    the returncode check can catch it. With that check removed, install
    returned the path and the CLI printed "installed".
    """
    answers, _ran = launchd
    answers["load"] = (5, "", "")
    with pytest.raises(service.ServiceLoadFailed) as exc:
        _install()
    assert "launchctl exited 5" in str(exc.value), (
        "a silent refusal still names what launchctl answered")
    assert service.plist_path().exists(), "the job definition is kept"


def test_a_first_install_is_not_refused_because_there_was_nothing_to_unload(
        launchd):
    """Requirement zero, the other direction.

    `install` unloads before it loads so a reinstall replaces the old job. On
    a first install there is nothing to unload and launchctl says so; that
    is expected, and must not be read as the install failing.
    """
    answers, ran = launchd
    answers["unload"] = (113, "", "Could not find specified service\n")
    answers["load"] = (0, "", "")
    path = _install()
    assert path == service.plist_path() and path.exists()
    assert [argv[1] for argv in ran] == ["unload", "load"]


# ------------------------------------------ a path with '&' broke the plist
def test_a_path_with_an_ampersand_wrote_a_plist_launchd_rejects(tmp_path,
                                                                monkeypatch):
    """Only the env values were escaped. The executable, working directory,
    log paths and PATH were interpolated raw, so a checkout under
    `~/R&D/` wrote XML that is not well-formed -- `plistlib` raises
    ExpatError on it -- and launchd refuses to load it.
    """
    odd = tmp_path / "R&D <tbot>"
    monkeypatch.setenv("PATH", "/opt/a&b/bin:/usr/bin")
    body = service.render_plist(executable=str(odd / "bin" / "tbot"),
                                working_dir=str(odd),
                                log_dir=str(odd / "logs"),
                                env={"TBOT_NOTE": "fish & <chips>"})
    job = plistlib.loads(body.encode())
    assert job["ProgramArguments"][0] == str(odd / "bin" / "tbot")
    assert job["WorkingDirectory"] == str(odd)
    assert job["StandardOutPath"] == str(odd / "logs" / "tbot.out.log")
    assert job["StandardErrorPath"] == str(odd / "logs" / "tbot.err.log")
    assert job["EnvironmentVariables"]["PATH"] == "/opt/a&b/bin:/usr/bin"
    assert job["EnvironmentVariables"]["TBOT_NOTE"] == "fish & <chips>"


def test_an_ordinary_path_still_renders_the_job_it_always_did(tmp_path,
                                                              monkeypatch):
    """The other direction: escaping must change nothing for a path with no
    markup in it, which is every install so far."""
    monkeypatch.setenv("PATH", "/usr/local/bin:/usr/bin:/bin")
    body = service.render_plist(executable="/opt/tbot/bin/tbot",
                                working_dir=str(tmp_path), port=8787,
                                log_dir=str(tmp_path / "logs"),
                                env={"TBOT_BROKER": "webull"})
    assert "<string>/opt/tbot/bin/tbot</string>" in body
    assert f"<key>WorkingDirectory</key><string>{tmp_path}</string>" in body
    job = plistlib.loads(body.encode())
    assert job["Label"] == service.LABEL
    assert job["ProgramArguments"] == ["/opt/tbot/bin/tbot", "--serve",
                                       "--port", "8787"]
    assert job["KeepAlive"] == {"SuccessfulExit": False}
    assert job["EnvironmentVariables"] == {
        "PATH": "/usr/local/bin:/usr/bin:/bin", "TBOT_BROKER": "webull"}


# ------------------------------- status read the sibling job as the bot
LIST_SIBLING_FIRST = (
    "PID\tStatus\tLabel\n"
    "241\t0\tai.wybe.tbot.morning-restart\n"
    "12250\t-15\tai.wybe.tbot\n"
    "-\t0\tcom.apple.SafariHistoryServiceAgent\n")


def test_service_status_reported_the_morning_restart_job_as_the_bot(launchd):
    """`LABEL in ln` is a substring match, and `ai.wybe.tbot.morning-restart`
    is loaded on this host. Whichever row launchctl listed first was reported
    as the bot's pid and exit code."""
    answers, _ran = launchd
    service.plist_path().parent.mkdir(parents=True, exist_ok=True)
    service.plist_path().write_text("x")
    answers["list"] = (0, LIST_SIBLING_FIRST, "")
    st = service.status()
    assert st["loaded"] is True
    assert st["pid"] == 12250
    assert st["last_exit"] == -15


def test_service_status_read_an_unloaded_bot_as_loaded_via_its_sibling(
        launchd):
    answers, _ran = launchd
    service.plist_path().parent.mkdir(parents=True, exist_ok=True)
    service.plist_path().write_text("x")
    answers["list"] = (0, "PID\tStatus\tLabel\n"
                          "241\t0\tai.wybe.tbot.morning-restart\n", "")
    st = service.status()
    assert st["installed"] is True
    assert st["loaded"] is False
