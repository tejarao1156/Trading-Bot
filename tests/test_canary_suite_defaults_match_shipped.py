"""Canary: where the suite's world differs from the shipped one, and only there (GA-B14 / GA-B25).

``tests/conftest.py`` changes two things for the whole suite so that the older files keep testing
what they were written for: the two paper-loss DEFAULTS (False as shipped, True in the suite) and
``webull_chain.CHAIN_CONCURRENCY`` (6 as shipped, 1 in the suite). Those are the two named in the
gap audit. A third such difference, added to a conftest fixture, to a test that edits ``DEFAULTS``
without putting it back, or to an import-time side effect, would be invisible: every test would
run in a world the bot does not. The canary reads the configuration in a **fresh interpreter**
(nothing a test or a fixture did can reach it) and compares it with what this process sees. A
difference that is not in the list below fails, and the failure names the key.

To add a deliberate difference, add it to ``KNOWN`` with the reason, and add a canary test that
reads it as shipped (``tests/test_canary_paper_halts_at_shipped_defaults.py`` is the model).

**What it does not catch (G5 verifier note 6, 21 Nov 2026).** It compares this process with a fresh
interpreter reading the SAME source, so it finds a difference between the suite's world and the
shipped one (a fixture, a test that edits ``DEFAULTS`` and leaves it, an import-time side effect).
It does not find a change of the shipped source itself: a ``DEFAULTS`` value edited in
``src/tbot/config.py`` is read the same way on both sides and passes. Only the two values named in
``test_the_two_known_differences_are_still_differences`` are pinned to their shipped value here
(``paper_loss_halts_enabled`` False, ``CHAIN_CONCURRENCY`` 6); every other default is guarded by its
own config test.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import tbot.config
import tbot.data.webull_chain as wc
from tbot.config import DEFAULTS

KNOWN_DEFAULTS = {
    "paper_loss_halts_enabled": "conftest holds it True for the old suite "
                                "(ship_the_paper_loss_switches_on_for_the_old_suite)",
    "paper_friction_budget_enabled": "conftest holds it True for the old suite",
    "long_term_entry_gate": "conftest holds it legacy_1m for the old suite (G-W, 6 Dec 2026: "
                            "hold_the_long_term_entry_gate_at_the_old_rule_for_the_old_suite); shipped is multi_tf",
}
KNOWN_CONSTANTS = {
    "CHAIN_CONCURRENCY": "conftest builds the chain at 1 unless a test asks "
                         "(_the_chain_fetch_asks_one_batch_at_a_time_unless_a_test_asks)",
}
CONSTANTS = ("CHAIN_CONCURRENCY", "CHAIN_RETRIES", "SNAPSHOT_REQUESTS_PER_60S",
             "LISTING_REQUESTS_PER_60S")

_PROBE = (
    "import json\n"
    "import tbot\n"
    "import tbot.data.webull_chain as wc\n"
    "from tbot.config import DEFAULTS\n"
    "import tbot.config\n"
    "print(json.dumps({'file': tbot.config.__file__,\n"
    "                  'defaults': {k: repr(v) for k, v in DEFAULTS.items()},\n"
    f"                  'constants': {{k: repr(getattr(wc, k)) for k in {CONSTANTS!r}}}}}))\n"
)


def _shipped() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("TBOT_")}
    done = subprocess.run([sys.executable, "-c", _PROBE], capture_output=True, text=True,
                          env=env, check=False, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_the_suite_ran_in_a_world_the_bot_does_not():
    shipped = _shipped()
    assert pathlib.Path(shipped["file"]).resolve() == pathlib.Path(tbot.config.__file__).resolve(), (
        "the fresh interpreter imported another checkout's tbot: it would be comparing this "
        f"process with different code ({shipped['file']} against {tbot.config.__file__})")

    differing = sorted(k for k, v in DEFAULTS.items()
                       if shipped["defaults"].get(k) != repr(v))
    missing = sorted(set(DEFAULTS) ^ set(shipped["defaults"]))
    constants = sorted(k for k in CONSTANTS if shipped["constants"][k] != repr(getattr(wc, k)))

    assert not missing, f"the suite and a fresh interpreter disagree on which keys exist: {missing}"
    unknown = [k for k in differing if k not in KNOWN_DEFAULTS]
    assert not unknown, (
        f"the suite runs these DEFAULTS differently from a fresh interpreter: {unknown}. "
        "A test or fixture changed them and did not put them back, or a conftest fixture was "
        "added. If deliberate, add the key to KNOWN_DEFAULTS with the reason, and add a canary "
        "that reads it as shipped.")
    unknown_constants = [k for k in constants if k not in KNOWN_CONSTANTS]
    assert not unknown_constants, (
        f"the suite runs these chain constants differently from a fresh interpreter: "
        f"{unknown_constants}")


def test_the_two_known_differences_are_still_differences():
    """If conftest stops holding them, the canaries that read them as shipped have nothing to
    catch and this list is stale: say so."""
    shipped = _shipped()
    for key in KNOWN_DEFAULTS:
        assert shipped["defaults"][key] != repr(DEFAULTS[key]), (
            f"the suite no longer differs from shipped on {key}: remove it from KNOWN_DEFAULTS")
    for key in KNOWN_CONSTANTS:
        assert shipped["constants"][key] != repr(getattr(wc, key)), (
            f"the suite no longer differs from shipped on {key}: remove it from KNOWN_CONSTANTS")
    assert shipped["defaults"]["paper_loss_halts_enabled"] == "False"
    assert shipped["defaults"]["long_term_entry_gate"] == "'multi_tf'", "the shipped default of the F2 gate is multi_tf"
    assert shipped["constants"]["CHAIN_CONCURRENCY"] == "6"
