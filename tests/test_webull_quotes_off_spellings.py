"""WB-4 verifier note N1: `armed_for` armed on any non-empty string.

An operator writing `TBOT_WEBULL_CHAIN=0` (or `false`, `off`, `no`) to keep
the chain builder disarmed instead ARMED it, because `armed_for` only checked
whether the string was non-empty and never asked whether it spelled "off".
`broker/registry.py` already guards the identically-shaped mistake for
`TBOT_ALLOW_WEBULL` (`_switched_on`, and its own
`test_an_arm_switch_written_false_arms_the_venue`); this file is the same
regression test for `tbot.data.webull_quotes.armed_for`.

Each test is mutation-proven: reinstating the old body of `armed_for` (`if
str(e.get(KEY, "")).strip(): armed.add(...)`) makes the corresponding test
fail, and restoring the fix makes it pass again.
"""

from tbot.data.webull_quotes import (
    ARM_KEY,
    TBOT_WEBULL_CHAIN,
    armed_for,
)

_OFF_SPELLINGS = ("0", "false", "off", "no", "FALSE", "Off", "  no  ")


def test_an_explicit_off_spelling_armed_the_chain_switch():
    """`TBOT_WEBULL_CHAIN=0`/`false`/`off`/`no` must disarm the chain, not
    arm it -- the exact WB-4 review finding (N1)."""
    for spelling in _OFF_SPELLINGS:
        armed = armed_for({TBOT_WEBULL_CHAIN: spelling})
        assert "chain" not in armed, (
            f"TBOT_WEBULL_CHAIN={spelling!r} armed the chain builder")


def test_an_explicit_off_spelling_armed_the_quotes_switch():
    """The overlay switch reads the same way -- `armed_for`'s own docstring
    says both switches are read identically, and a fix that only touched the
    chain spelling would leave the same mistake live on `ARM_KEY`."""
    for spelling in _OFF_SPELLINGS:
        armed = armed_for({ARM_KEY: spelling})
        assert "quotes" not in armed, (
            f"{ARM_KEY}={spelling!r} armed the quotes overlay")


def test_an_on_spelling_still_arms_the_chain_switch():
    """The fix must not overcorrect into refusing everything: `1`, the
    documented spelling, still arms -- only the explicit off spellings
    changed meaning."""
    assert armed_for({TBOT_WEBULL_CHAIN: "1"}) == frozenset({"chain"})
    assert armed_for({ARM_KEY: "1"}) == frozenset({"quotes"})


def test_absence_and_whitespace_still_do_not_arm():
    """Unset and blank stay off, exactly as before this fix -- only the
    explicit off spellings were previously misread."""
    assert armed_for({}) == frozenset()
    assert armed_for({TBOT_WEBULL_CHAIN: "   ", ARM_KEY: ""}) == frozenset()
