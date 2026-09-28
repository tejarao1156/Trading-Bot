"""A18 recheck (OPENW-1, BLOCKING): the balance's age still hid past its own
field, one hop further downstream than the fix that added it.

Commit 5c053e2 gave :class:`tbot.broker.base.VenueHealth` a ``balance_at``
field and made :class:`tbot.broker.webull.WebullBroker` populate it correctly
-- both are proven by ``tests/test_webull_balance_honesty.py``, which is
outside this file's scope and stays green.

The review found that value never crosses into the surface an operator
actually reads. Traced two hops past ``health()``:

1. ``tbot.app.Application._venue_status`` builds ``VenueStatus`` field by
   field with ``getattr(reading, ...)`` for ``connected``, ``detail``,
   ``balance`` and ``account`` -- never ``reading.balance_at``.
2. ``tbot.web.api.VenueStatus`` has no ``balance_at`` field to receive it, and
   ``/api/webull``'s ``broker_balance_as_of`` is still computed from
   ``checked_at`` (stamped fresh every cycle), exactly the pre-fix behaviour
   A18 measured: "a balance up to 5 minutes old is published beside a fresh
   checked_at".

**NOT FIXED in this change.** Closing it means editing
``src/tbot/app.py`` and ``src/tbot/web/api.py``, both outside OPENW-1's file
group (``src/tbot/broker/webull.py``, ``src/tbot/broker/base.py``) under this
repository's file-disjoint parallel-build convention (CLAUDE.md, "Working
with BMAD" section 2b: "Give one shared file to exactly one group"). Recorded
here, following the same pattern as
``tests/test_an_unknown_was_served_as_a_definite_answer.py``'s
``test_a_venue_nobody_checked_was_served_as_measured_disconnected``: an
``xfail(strict=True)`` so the suite stays green today and fails loudly -- an
unexpected pass -- the day the wiring is completed and this marker goes stale.
"""
import datetime as dt

import pytest

from tbot.broker.base import VenueHealth


class _WithABalanceOlderThanItsCheck:
    """A fake broker whose ``health()`` answers exactly like Webull's: a
    ``checked_at`` stamped now, and a ``balance_at`` several minutes older."""

    venue = "webull"

    def __init__(self, checked_at: dt.datetime, balance_at: dt.datetime):
        self._checked_at = checked_at
        self._balance_at = balance_at

    def health(self) -> VenueHealth:
        return VenueHealth(connected=True, detail="ok",
                           checked_at=self._checked_at, balance=1_000_000.0,
                           balance_at=self._balance_at)


@pytest.mark.xfail(strict=True, reason=(
    "NOT FIXED in this change (OPENW-1 recheck, A18 BLOCKING): "
    "tbot.app.Application._venue_status builds VenueStatus via getattr for "
    "connected/detail/balance/account and never reads reading.balance_at "
    "(src/tbot/app.py, _venue_status). Fixing this is outside OPENW-1's file "
    "group (src/tbot/broker/webull.py, src/tbot/broker/base.py). Strict, so "
    "it fails the day _venue_status forwards the field and this marker is "
    "stale."))
def test_venue_status_never_carried_the_balances_own_age(tmp_path):
    from tbot.app import build

    checked_at = dt.datetime(2026, 9, 27, 12, 5, tzinfo=dt.UTC)
    balance_at = dt.datetime(2026, 9, 27, 12, 0, tzinfo=dt.UTC)

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        app.engine.broker = _WithABalanceOlderThanItsCheck(checked_at,
                                                            balance_at)
        status = app._venue_status(checked_at)
        assert getattr(status, "balance_at", None) == balance_at, (
            "the balance's own fetch time never reached VenueStatus; a "
            "reader still cannot tell the balance from the check that "
            "happened to run alongside it")
    finally:
        app.close()


@pytest.mark.xfail(strict=True, reason=(
    "NOT FIXED in this change (OPENW-1 recheck, A18 BLOCKING): "
    "tbot.web.api.VenueStatus (src/tbot/web/api.py) has no balance_at field, "
    "so constructing one with it raises TypeError, and /api/webull's "
    "broker_balance_as_of is still computed from checked_at (api.py, the "
    "webull() handler), exactly the staleness A18 measured. Fixing this is "
    "outside OPENW-1's file group. Strict, so it fails the day the field "
    "exists and the endpoint reads it, and this marker is stale."))
def test_the_webull_endpoint_never_served_the_balances_own_age():
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, VenueStatus, create_app

    checked_at = dt.datetime(2026, 9, 27, 12, 5, tzinfo=dt.UTC)
    balance_at = dt.datetime(2026, 9, 27, 12, 0, tzinfo=dt.UTC)

    # Raises TypeError today: VenueStatus takes no such keyword. That failure
    # is itself the finding -- caught here as the expected (xfail) outcome.
    status = VenueStatus(venue="webull", connected=True, checked_at=checked_at,
                         balance=1_000_000.0, balance_at=balance_at)
    cfg = {"symbol": "TSLA", "capital": 1000.0, "dry_run": True,
           "max_position_fraction": 0.25, "max_cost_per_contract": 400.0,
           "max_chain_staleness_s": 1200}
    st = DashboardState(config=cfg, venue_status=status)
    body = TestClient(create_app(st)).get("/api/webull").json()

    assert body["broker_balance_as_of"] == balance_at.isoformat(), (
        "an operator polling /api/webull five minutes after a fill moved the "
        "venue balance still sees a timestamp that says 'now' (checked_at) "
        "beside a figure that is actually minutes stale -- the exact A18 "
        "scenario, unfixed at the one place an operator reads it")
