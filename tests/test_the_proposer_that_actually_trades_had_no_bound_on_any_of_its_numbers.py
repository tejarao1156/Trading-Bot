"""Eight of thirteen round trips came from `opening_drive`. None of its seven
editable numbers had a `BOUNDS` entry, so a settings row could set any of them
to anything and `apply_overlay` would accept it in silence.

The one that mattered most is coupled to a constant in a different package by
arithmetic and by nothing else. ``opening_drive_start_min`` is 16.0 minutes
after the official open; the chain the proposal is priced from is
``ASSUMED_DELAY_S`` = 900s behind. At open+16 the freshest chain content is
stamped one minute *after* the bell. At open+14 it is stamped one minute
*before* it -- the previous session's book, wearing today's clock.

That is measured rather than argued: every opening-window Nasdaq book in the
recorded store is 100.0% identical, mid for mid, to the previous session's last
book, while the first book after open+15m is 0.0% identical on 538-558 shared
contracts. One minute is the entire margin, and nothing in the build knew the
two numbers were related.
"""
from tbot.config import DEFAULTS
from tbot.data.nasdaq_chain import ASSUMED_DELAY_S
from tbot.storage.config_table import BOUNDS, NOT_YET_READ, validate_overlay

DRIVE_KEYS = sorted(k for k in DEFAULTS if k.startswith("opening_drive_"))


def test_every_number_the_opening_drive_reads_has_a_bound():
    """A key with no `BOUNDS` entry is accepted at any value a row can hold."""
    numeric = [k for k in DRIVE_KEYS
               if isinstance(DEFAULTS[k], (int, float))
               and not isinstance(DEFAULTS[k], bool)
               and k not in NOT_YET_READ]
    assert numeric, "the opening drive has no numeric settings at all"
    unbounded = [k for k in numeric if k not in BOUNDS]
    assert not unbounded, (
        "on the money path and settable to anything: " + ", ".join(unbounded))


def test_the_start_of_the_window_is_floored_at_the_chain_delay():
    """The floor is not a taste. Below it the drive prices last session's book.

    This asserts the *relationship*, so raising ``ASSUMED_DELAY_S`` without
    raising the floor fails the build rather than silently spending the margin.
    """
    lo, hi = BOUNDS["opening_drive_start_min"]
    assert lo >= ASSUMED_DELAY_S / 60.0, (
        f"a row may start the drive at open+{lo:g}m while the chain is "
        f"{ASSUMED_DELAY_S / 60.0:g}m behind, so the entry would be priced "
        f"from a book stamped before the bell")
    assert lo <= DEFAULTS["opening_drive_start_min"] <= hi, (
        "the shipped default is outside its own bound")


def test_a_settings_row_below_the_chain_delay_is_refused_not_clamped():
    """`apply_overlay` obeys an unbounded row in silence; this proves it cannot.

    Refused rather than clamped is the existing house rule: a clamp would let
    the table believe it had set something it had not.
    """
    accepted, complaints = validate_overlay(
        {"opening_drive_start_min": 5.0}, DEFAULTS)
    assert "opening_drive_start_min" not in accepted
    assert any("opening_drive_start_min" in c for c in complaints), complaints

    ok, _ = validate_overlay({"opening_drive_start_min": 20.0}, DEFAULTS)
    assert ok["opening_drive_start_min"] == 20.0, \
        "a value inside the range must still be settable"


def test_no_shipped_default_sits_outside_its_own_bound():
    """A bound the default itself violates refuses the configuration the bot
    was built with, which is a worse failure than having no bound at all."""
    outside = [(k, DEFAULTS[k], BOUNDS[k]) for k in BOUNDS
               if k in DEFAULTS
               and isinstance(DEFAULTS[k], (int, float))
               and not isinstance(DEFAULTS[k], bool)
               and not (BOUNDS[k][0] <= DEFAULTS[k] <= BOUNDS[k][1])]
    assert not outside, outside
