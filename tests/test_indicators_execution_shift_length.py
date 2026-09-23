"""`shift_for_execution` must return exactly one flag per input bar.

Audit W3-18 (BLIND-RUN-BCD-W3 survivors[47]): `shift_for_execution([])`
returned `[False]`, a one-bar answer to a zero-bar question. A caller that
zips the shifted flags against its bars, or indexes them by bar position,
would be handed a bar that does not exist. Missing data must never become
invented data, and an empty series is the plainest case of missing data.
"""

from tbot.compute.indicators import shift_for_execution


def test_execution_shift_of_an_empty_series_invented_a_bar():
    assert shift_for_execution([]) == []


def test_execution_shift_length_matches_input_for_every_short_series():
    """Both directions: the fix must not drop the first shifted signal either."""
    assert shift_for_execution([True]) == [False]
    assert shift_for_execution([True, False]) == [False, True]
    assert shift_for_execution([False, True, True]) == [False, False, True]
    for n in range(6):
        assert len(shift_for_execution([True] * n)) == n
