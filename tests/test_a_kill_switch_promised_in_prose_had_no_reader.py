"""The source list told the operator a switch turned Cboe off. Nothing read it.

The comment above the ``cboe_delayed`` spec said Cboe "can be turned off with
TBOT_SOURCE_CBOE_ENABLED=false". `config` maps that variable onto
``source_cboe_enabled``, and no module reads that key -- `storage.config_table`
already lists it in `NOT_YET_READ` and says in its own comment that "the prose
is wrong and the switch is inert". The spec hardcodes ``enabled=True``. An
operator following the documented off switch during an incident would have
changed nothing and been told nothing.

Measured by the audit (BLIND-RUN-BCD-W2 DS-15) with a grep over ``src``: the
variable appeared only in two comments, the key only in `config.DEFAULTS` and
in `NOT_YET_READ`.

The fix is the prose, not a new reader. `config.DEFAULTS` gives
``source_cboe_enabled`` a default of ``False``, so wiring the key as declared
would switch off the critical chain source the operator enabled on 2026-09-04
-- the one that returned 4,516 usable quotes where Yahoo returned 52. This file
fails the build if a source's text names an environment switch that nothing
reads, which is the general form of the mistake.
"""
import ast
import pathlib
import re

from tbot.config import DEFAULTS
from tbot.data.sources import CHAIN_SOURCES
from tbot.storage.config_table import NOT_YET_READ

SRC = pathlib.Path(__file__).resolve().parent.parent / "src" / "tbot"
SOURCES_PY = SRC / "data" / "sources.py"


def _string_literals() -> set[str]:
    """Every string constant in ``src`` that is exactly one token long."""
    found: set[str] = set()
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and re.fullmatch(r"TBOT_[A-Z0-9_]+", node.value)):
                found.add(node.value)
    return found


def _has_reader(variable: str, literals: set[str]) -> bool:
    if variable in literals:
        return True                     # read by name somewhere in src
    key = variable.removeprefix("TBOT_").lower()
    return key in DEFAULTS and key not in NOT_YET_READ


def test_a_kill_switch_promised_in_prose_had_no_reader():
    literals = _string_literals()
    named = set(re.findall(r"TBOT_[A-Z0-9_]+", SOURCES_PY.read_text("utf-8")))
    inert = sorted(v for v in named if not _has_reader(v, literals))
    assert not inert, (
        f"sources.py tells the operator about {inert}, and nothing reads "
        f"{'it' if len(inert) == 1 else 'them'}")


def test_the_prose_fix_did_not_switch_cboe_off():
    """The other direction: the critical chain source stays on."""
    cboe = next(s for s in CHAIN_SOURCES if s.name == "cboe_delayed")
    assert cboe.enabled is True
    assert cboe.critical is True
