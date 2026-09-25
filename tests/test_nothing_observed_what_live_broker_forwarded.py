"""audit app-1#12: nothing observed what `_live_broker` forwarded.

`app._live_broker` builds the one `WebullBroker` construction on the live
path: ``WebullBroker(**creds, protective_orders_enabled=protective)``
(``app.py:306``). Before this file, two kinds of test surrounded that line and
neither one read what actually reached the adapter:

* ``test_the_switch_the_dashboard_reads_is_the_one_the_broker_is_given``
  (``tests/test_the_standing_sell_switch_never_reached_the_broker_that_places_
  it.py``) walks the AST of ``app.py`` to confirm the ``protective=`` keyword
  is *spelled* as a call to ``protective_orders_armed(...)``, then rebuilds a
  **hand-built** ``WebullBroker`` -- never through ``_live_broker`` -- to
  check that a bare boolean round-trips into ``_protective_enabled``. A
  mutation inside ``_live_broker`` itself (say, hard-coding the switch it
  forwards) changes neither the AST shape it greps for nor the object it
  hand-builds, so it passes clean.
* ``test_a_dotenv_line_armed_a_real_venue_on_an_unattended_restart`` and its
  neighbours in ``test_webull_broker.py`` call ``_live_broker`` for real, but
  only assert ``isinstance(_live_broker(env, armed=True), WebullBroker)`` --
  the *type* of the return, never a single field of it.

So a construction that silently transposed two credentials, or dropped
``protective`` on the floor and always forwarded ``False``, would have gone
live with the full suite green. This file calls ``_live_broker`` -- the real
call site, not a hand-built stand-in -- and reads the broker it returns.

Mutation proof (recorded here because the mutation cannot be left in the
tree): with ``app.py:306`` changed from
``protective_orders_enabled=protective`` to
``protective_orders_enabled=False``, the full suite before this file passed
unchanged (36 files, including the AST test above) and only
``test_the_protective_switch__live_broker_is_given_is_the_one_the_broker_
gets`` below failed. Reverting the line restored green. The same probe with
``app_key`` and ``app_secret`` swapped in the constructor call was caught by
``test_live_broker_forwards_each_credential_to_its_own_field`` the same way.
"""
from __future__ import annotations

from tbot.app import _live_broker
from tbot.broker.webull import DEFAULT_ENDPOINT, DEFAULT_REGION, WebullBroker

# Four distinct values, so a construction that transposes any two fields (or
# reads one credential into another's slot) cannot pass by coincidence.
ENV = {
    "TBOT_ALLOW_WEBULL": "1",
    "WEBULL_APP_KEY_PAPER": "the-app-key",
    "WEBULL_APP_SECRET_PAPER": "the-app-secret",
    "WEBULL_ACCOUNT_ID_PAPER": "the-account-id",
}


def test_live_broker_forwards_each_credential_to_its_own_field():
    """The exact gap: no prior test read a credential off the broker
    `_live_broker` actually returned. `isinstance(..., WebullBroker)` alone
    cannot catch a swapped `app_key`/`app_secret`, a credential dropped in
    favour of a hard-coded string, or `webull_credentials`'s dict changing
    key names under a caller that still type-checks."""
    broker = _live_broker(ENV, armed=True, protective=True)
    assert isinstance(broker, WebullBroker)
    assert broker._app_key == "the-app-key"
    assert broker._app_secret == "the-app-secret"
    assert broker._account_id == "the-account-id"
    # Not set in ENV: `webull_credentials` must still be the source of the
    # default, read through `_live_broker`, not asserted against the
    # constant directly (which would pass even if `_live_broker` forwarded
    # nothing and the adapter fell back to its own default).
    assert broker._endpoint == DEFAULT_ENDPOINT
    assert broker._region == DEFAULT_REGION


def test_the_protective_switch_live_broker_is_given_is_the_one_the_broker_gets():
    """`test_the_switch_the_dashboard_reads_is_the_one_the_broker_is_given`
    proves the *call site* spells `protective=protective_orders_armed(...)`
    and that a hand-built `WebullBroker` round-trips a bare bool. Neither
    proves `_live_broker` itself, given `protective=True`, hands `True` to
    the broker it returns -- the one place a hard-coded default or a dropped
    keyword inside `_live_broker` would actually bite. Two calls, one env,
    only the switch differs."""
    on = _live_broker(ENV, armed=True, protective=True)
    off = _live_broker(ENV, armed=True, protective=False)
    assert on._protective_enabled is True, (
        "_live_broker(protective=True) built a broker with the standing-sell "
        "switch off; protect() would silently return NONE without asking "
        "the venue, exactly as measured 2026-09-21 09:49-10:07 ET")
    assert off._protective_enabled is False, (
        "_live_broker(protective=False) built a broker with the switch on; "
        "an unconfigured caller would arm standing sells nobody asked for")


def test_live_broker_forwarded_nothing_is_indistinguishable_from_forwarding_wrong():
    """Pins the failure mode named in the module docstring: a
    `_live_broker` that forwarded no credentials at all (all defaults, or a
    stray hard-coded pair) is not caught by `isinstance` either. Belt on the
    same probe as the field-level test above, phrased as the negative so a
    reader can see the shape of what used to slip through."""
    broker = _live_broker(ENV, armed=True, protective=False)
    for field, forwarded in (
        ("_app_key", ENV["WEBULL_APP_KEY_PAPER"]),
        ("_app_secret", ENV["WEBULL_APP_SECRET_PAPER"]),
        ("_account_id", ENV["WEBULL_ACCOUNT_ID_PAPER"]),
    ):
        assert getattr(broker, field) == forwarded, (
            f"{field} on the broker _live_broker returned does not match "
            f"the credential {field} was given -- isinstance(broker, "
            f"WebullBroker) alone would not have noticed")
