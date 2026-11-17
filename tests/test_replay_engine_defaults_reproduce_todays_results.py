"""LEARNING-LOOP T1.4 part A is additive: the old call shapes give the old numbers.

Every figure below was captured by running the unchanged code on the same
fixtures before part A was written. A change that moves one of them has changed
a replay result somebody already published, which part A must never do.

These pass before and after part A by design. They are guards, not
regressions of a mistake, so they were proved the other way: forwarding the
quote's age to ``should_exit`` unconditionally turns the quote-age golden below
red, and the ladder golden in ``test_exit_ladder_takes_the_live_rung_inputs.py``
with it.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import replace

import pytest

from tbot.research.option_book_replay import replay_round_trip
from tbot.risk.exits import ExitRules
from tests.test_intraday_exit_replay import _row as cbbo_row
from tests.test_intraday_exit_replay import _run
from tests.test_option_book_replay import _snapshots, _trip, _walk


def test_a_cached_session_replays_to_the_same_round_trip_as_before(tmp_path):
    """The recorded-minutes loop: buy at the ask, sell at the bid, target, R6 refusal."""
    result = _run(tmp_path, [
        cbbo_row(0, 1, 0.99, 1.01),
        cbbo_row(1, 1, 0.99, 1.01),
        cbbo_row(2, 1, 1.60, 1.64),
        cbbo_row(3, 1, 1.55, 1.59),
    ])
    trade, = result.trades
    assert trade.occ_symbol == "TSLA260918C00370000"
    assert trade.entry_ask == pytest.approx(1.01)
    assert trade.exit_bid == pytest.approx(1.55)
    assert trade.exit_mid == pytest.approx(1.57)
    assert trade.exit_reason == "target"
    assert trade.fees == pytest.approx(0.121483, abs=1e-6)
    assert trade.opened_at == dt.datetime(2026, 9, 11, 13, 32, tzinfo=dt.UTC)
    assert trade.closed_at == dt.datetime(2026, 9, 11, 13, 34, tzinfo=dt.UTC)
    assert dict(result.risk_refusals) == {"R6": 1}
    assert dict(result.exit_reasons) == {"target": 1}


def test_a_recorded_book_round_trip_replays_to_the_same_exit_as_before(tmp_path):
    """The recorded-option-book loop: decided on one observation, filled on the next."""
    rows = _walk([(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 1.60, 1.64), (3, 1.45, 1.49)])
    result = replay_round_trip(_trip(entry=1.00, opened_min=0, closed_min=3),
                               _snapshots(tmp_path, rows))
    assert result.ladder_reason == "target"
    assert result.ladder_exit_bid == pytest.approx(1.45)
    assert result.ladder_exit_mid == pytest.approx(1.47)
    assert result.ladder_net == pytest.approx(44.878723, abs=1e-5)
    assert result.ladder_fees == pytest.approx(0.121277, abs=1e-6)
    assert result.ladder_exit_at == dt.datetime(2026, 9, 18, 13, 33, tzinfo=dt.UTC)
    assert result.ladder_decided_at == dt.datetime(2026, 9, 18, 13, 32, tzinfo=dt.UTC)
    assert result.observations_read == 3


def test_a_recorded_lot_that_quick_profit_would_sell_is_held_when_only_the_quote_age_is_passed(
        tmp_path):
    """The recorded-book loop has always passed ``quote_age_s`` for the trail.

    The lot is +$15 on a $12 quick-profit tier from the third observation, with
    a measured quote age of 5 s on every row. The old ladder never forwarded the
    age to ``should_exit``, so the tier stayed silent and the lot rode to the end
    of the recording. If the age leaked to ``should_exit`` by default the tier
    would sell it at 13:33 -- so this is the default's guard. Captured from the
    unchanged code at 4a617155.
    """
    rows = _walk([(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 1.12, 1.14),
                  (3, 1.14, 1.16), (4, 1.15, 1.17), (5, 1.15, 1.17)],
                 quote_age_s=5.0)
    rules = replace(ExitRules(), quick_profit_enabled=True)
    result = replay_round_trip(_trip(entry=1.00, opened_min=0, closed_min=5),
                               _snapshots(tmp_path, rows), rules=rules)
    assert result.ladder_reason == "data_end"
    assert result.ladder_is_data_end is True
    assert result.ladder_decided_at is None
    assert result.ladder_exit_bid == pytest.approx(1.15)
    assert result.ladder_net == pytest.approx(14.879341, abs=1e-5)
    assert result.observations_read == 5
