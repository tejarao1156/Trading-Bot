"""W2-LEARN (21 Nov 2026), named after the mistake: ``config_sync._NAMED_ONCE`` outlived its test.

``apply_overlay`` names a deliberate settings row at INFO once per process (S-C11). In a suite that is
many boots in one process the memory made a row named by one test silent in the next, so a test that
asserts the INFO line passed or failed by the order it ran in: run in reverse, 
``test_a_row_the_shadow_mechanism_itself_wrote_is_not_reported_stale.py::
test_the_boot_told_the_operator_to_clear_a_row_shadow_auto_promotion_wrote`` failed, because the test
after it in the file names the same row at the same value first. ``tests/conftest.py`` now clears the
memory before and after every test.

The two tests below run in file order: the first leaves a name in the memory, the second must not see it.
"""
from __future__ import annotations

from tbot.storage import config_sync

STAMP = ("row", "a_key_only_this_test_file_uses", "1")


def test_a_row_named_in_one_test_was_still_remembered_by_the_next_first_half():
    assert not config_sync._NAMED_ONCE, "the memory was not empty at the start of a test"
    assert config_sync._first_time(STAMP) is True
    assert config_sync._first_time(STAMP) is False, "within one test the memory still works"


def test_a_row_named_in_one_test_was_still_remembered_by_the_next_second_half():
    assert not config_sync._NAMED_ONCE, "a row named by the test before was still remembered"
    assert config_sync._first_time(STAMP) is True
