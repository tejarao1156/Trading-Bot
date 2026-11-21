"""UIS-6 (labels), 20 Nov 2026: the plain name of the refusal code hunk H1 adds.

Hunk H1 (`app._refusal_code`, in group G2's file, applied by the integrator after G2 merges) files
three of the engine's own lines under codes that say what they are. `ENTRY_NOT_FILLED` is new, and the
panel's wording for it is this group's half: it must exist before the code does, or the panel would
print "ENTRY_NOT_FILLED - no plain name yet". The tests of the hunk itself are in
`tests/test_p21_hunks_h1_h2.py` (RED until the hunk is applied).
"""
from tbot.web.api import _SYNTHETIC_REFUSALS, _refusal_plain


def test_a_new_refusal_code_reached_the_panel_with_no_plain_name():
    plain = _refusal_plain("ENTRY_NOT_FILLED")
    assert plain and "filled nothing" in plain
    assert plain != _refusal_plain("NO_CANDIDATE"), "it must not read as 'nothing worth buying'"
    assert "ENTRY_NOT_FILLED" in _SYNTHETIC_REFUSALS


def test_a_held_lot_with_no_quote_was_called_an_exit_that_could_not_be_sent():
    assert "held lot had no fresh quote" in _refusal_plain("EXIT_BLOCKED")
