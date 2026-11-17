"""The nightly's LaunchAgent template and its README (LEARNING-LOOP T3.4, plan P10).

Nothing installs the agent: the operator does, with two commands. A template that does not parse,
that runs at normal priority, or that starts when it is loaded would each cost the live bot.
"""
from __future__ import annotations

import plistlib
import re
from pathlib import Path

OPS = Path(__file__).resolve().parents[1] / "docs" / "ops"
TEMPLATE = OPS / "ai.wybe.tbot.rule-loop-nightly.plist.template"


def _filled() -> dict:
    text = TEMPLATE.read_text()
    for placeholder, value in (("__REPO__", "/r"), ("__PYTHON__", "/r/.venv/bin/python"),
                               ("__LOGS__", "/r/logs")):
        text = text.replace(placeholder, value)
    assert "__" not in text.replace("__init__", "")
    return plistlib.loads(text.encode())


def test_the_launchagent_template_did_not_parse_once_filled_in():
    plist = _filled()
    assert plist["Label"] == "ai.wybe.tbot.rule-loop-nightly"
    assert plist["ProgramArguments"][:3] == ["/r/.venv/bin/python", "/r/scripts/rule_loop.py",
                                             "nightly"]


def test_the_launchagent_ran_at_the_priority_of_the_live_bot():
    plist = _filled()
    assert plist["Nice"] == 19 and plist["LowPriorityIO"] is True
    assert plist["ProcessType"] == "Background"


def test_the_launchagent_started_the_moment_it_was_loaded_or_inside_market_hours():
    plist = _filled()
    assert plist["RunAtLoad"] is False
    start = plist["StartCalendarInterval"]
    assert (start["Hour"], start["Minute"]) == (16, 25)     # inside the runner's own window


def test_the_launchagent_carried_a_budget_the_runner_does_not_keep():
    args = _filled()["ProgramArguments"]
    assert args[args.index("--budget-minutes") + 1] == "45"


def test_the_template_set_a_python_path_that_splits_at_the_repository_colon():
    assert "PYTHONPATH" not in TEMPLATE.read_text().split("-->")[-1]


def test_the_readme_lacked_the_two_install_commands_and_the_limits():
    text = (OPS / "README.md").read_text()
    fences = re.findall(r"```\n(.*?)```", text, re.S)
    assert any("sed -e" in f and "~/Library/LaunchAgents/" in f for f in fences)
    assert any("launchctl bootstrap" in f for f in fences)
    for needle in ("16:20", "05:30", "05:45", "09:00", "45 minutes", "1 GB", "rule_loop_enabled",
                   "approve", "canary", "bootout"):
        assert needle in text, needle


def test_the_readme_and_the_template_promised_a_replay_the_same_evening():
    readme = (OPS / "README.md").read_text()
    for text in (readme, TEMPLATE.read_text()):
        assert "tbot.lock" in text and "next trading day" in text and "06:15" in text
    assert "Friday's session on Monday evening, not on Saturday" in " ".join(readme.split())
    assert "one day of lag" not in readme               # the rule is finality, not a fixed lag
