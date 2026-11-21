"""Hunk H-M1 (text for W2-PAGE or the integrator; RED until it is applied): M-1's page consequence.

M-1 made ``long_term_exits.decide`` sell AT exactly +15% and -20% (``EDGE_TOLERANCE``). The page's
own trigger prices for a ``long_term`` lot (``web/api.py`` ``_trigger_cent``, called from the
positions panel's ``long_term_side`` branch) still compared a bare float ratio, so for an entry of
$8.00 it showed a target of $9.21 and a stop of $6.39 while the code now sells at $9.20 and $6.40:
a displayed trigger one cent past the point where the exit fires, which is the mistake
``_trigger_cent``'s own docstring says it exists to prevent.

The hunk (``src/tbot/web/api.py``):

1. ``_trigger_cent(entry, fraction, *, up, tolerance=0.0)``; its stepping test becomes
   ``(change >= fraction - tolerance) if up else (change <= -fraction + tolerance)``.
2. The ``long_term_side`` branch passes the module's own margin:
   ``_trigger_cent(entry, prof.take_profit_fraction, up=True, tolerance=EDGE_TOLERANCE)`` and the
   same for the stop (``from tbot.paper_trading.risk.long_term_exits import EDGE_TOLERANCE``).
   The shared-ladder callers keep ``tolerance=0.0``: ``should_exit`` was not changed.

The patch file is ``hunks/H-M1-page-trigger.patch`` (checked with ``git apply --check`` on the
group's head; with it applied, this file, ``tests/test_positions_panel_long_term_lot.py`` and
``tests/test_dashboard_truth.py`` pass: 40 tests in a scratch copy). The oracle is ``decide``
itself, never a typed number.
"""
import datetime as dt

import pytest
from test_positions_panel_long_term_lot import HELD, _client, _row

from tbot.market_calendar import ET
from tbot.paper_trading.compute.long_term import LongTermProfile
from tbot.paper_trading.risk.long_term_exits import LongTermExitReason, decide

NOW = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
PROFILE = LongTermProfile(capital_dollars=2000.0, max_cost_per_contract=1000.0, min_dte=14,
                          target_dte=28, max_dte=90, take_profit_fraction=0.15,
                          stop_fraction=0.20, max_hold_days=45, max_fires_per_day=2,
                          event_flatten_lead_days=3)


def _fires(entry: float, bid: float):
    return decide(now=NOW, entry_price=entry, mark=bid, sellable=bid, opened_at=NOW,
                  expiry=dt.date(2026, 10, 30), config={}, next_event_date=None,
                  printed_bid=bid, quote_age_s=5.0, profile=PROFILE).reason


def _first_cent_that_sells(entry: float) -> float:
    cents = round(entry * 100)
    while _fires(entry, cents / 100.0) is not LongTermExitReason.TARGET:
        cents += 1
    return cents / 100.0


def _last_cent_that_stops(entry: float) -> float:
    cents = round(entry * 100)
    while _fires(entry, cents / 100.0) is not LongTermExitReason.STOP:
        cents -= 1
    return cents / 100.0


@pytest.mark.parametrize("entry", [8.00, 5.00, 2.52, 11.11, 1.11, 4.80])
def test_the_page_showed_a_long_term_trigger_a_cent_past_where_the_sale_fires(snapshot, entry):
    row = _row(_client(held=(HELD,), long_term_occs=(HELD,), snapshot=snapshot, entry=entry))
    assert row["target_price"] == pytest.approx(_first_cent_that_sells(entry)), row["target_price"]
    assert row["stop_price"] == pytest.approx(_last_cent_that_stops(entry)), row["stop_price"]
