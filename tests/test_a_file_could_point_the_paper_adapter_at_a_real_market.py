"""A file could point the paper adapter at a real market.

``app._WEBULL_ARMED_AT_START`` reads ``TBOT_ALLOW_WEBULL`` before
``load_dotenv`` so that "it must not be possible to point this system at a real
market from a file" (``webull.py``, ``protective_orders_armed``). The endpoint
was never under that rule. ``webull_credentials`` reads ``WEBULL_ENDPOINT`` off
the merged environment, ``WebullBroker.__init__`` stored whatever it was given,
and ``_api`` handed it to ``client.add_endpoint``. Run before this fix:
``_live_broker({creds, WEBULL_ENDPOINT: 'api.webull.com'}, armed=True)``
returned ``WebullBroker(endpoint='api.webull.com')`` and logged
``LIVE VENUE ARMED``. The registry's Webull row is ``real_money=False`` --
"paper account at api.sandbox.webull.com" -- so ``TBOT_ALLOW_REAL_MONEY`` was
never consulted either.

And ``WEBULL_ENDPOINT='   '`` gave the endpoint ``''``, because the ``or`` ran
before the ``strip``.

The adapter is a paper adapter. It now refuses any host but the paper one at
construction, and both constructors in ``src`` (``app._live_broker`` and
``registry._webull_sandbox``) already catch a construction failure, log it and
return ``None``. Pointing it at a real market is a code change, reviewed, not a
line in a file.

Requirement zero: the live bot's ``.env`` sets ``WEBULL_ENDPOINT`` to exactly
``api.sandbox.webull.com`` (checked read-only on 2026-09-23; every one of the 80
``LIVE VENUE ARMED`` lines in ``logs/tbot.err.log`` names that host), and that is
tested below to still build.
"""
import pytest

from tbot.broker.base import BrokerError
from tbot.broker.webull import DEFAULT_ENDPOINT, WebullBroker, webull_credentials

# Design §11.1 (2026-09-24 evening): the operator renamed these in `.env`, and
# the paper venue now reads ONLY the `_PAPER` names.
CREDS = {"WEBULL_APP_KEY_PAPER": "k", "WEBULL_APP_SECRET_PAPER": "s",
         "WEBULL_ACCOUNT_ID_PAPER": "a"}


@pytest.mark.parametrize("host", [
    "api.webull.com",
    "https://api.webull.com",
    "evil.example.com",
])
def test_a_production_endpoint_in_the_paper_slot_armed_real_money_trading(host):
    """§11.1's named regression test: `WEBULL_ENDPOINT_PAPER` pointed at a real
    market must never build a venue, whatever spelling it arrives in."""
    from tbot.app import _live_broker

    env = {**CREDS, "WEBULL_ENDPOINT_PAPER": host}
    assert _live_broker(env, armed=True) is None, (
        f"a line in .env pointed the paper adapter at {host}")
    with pytest.raises(BrokerError):
        WebullBroker(**webull_credentials(env))


def test_a_file_could_point_the_registry_adapter_at_a_real_market():
    from tbot.broker.registry import _webull_sandbox

    assert _webull_sandbox(
        {**CREDS, "WEBULL_ENDPOINT_PAPER": "api.webull.com"}) is None


def test_a_blank_endpoint_line_became_an_empty_host():
    creds = webull_credentials({**CREDS, "WEBULL_ENDPOINT_PAPER": "   "})
    assert creds["endpoint"] == DEFAULT_ENDPOINT, creds["endpoint"]


@pytest.mark.parametrize("line", [
    None,                          # unset
    "api.sandbox.webull.com",      # exactly what the live .env carries
    " api.sandbox.webull.com \n",
])
def test_the_paper_host_the_live_bot_uses_still_builds(line):
    """Requirement zero: the configuration running tonight must still arm."""
    from tbot.app import _live_broker

    env = dict(CREDS) if line is None else {**CREDS, "WEBULL_ENDPOINT_PAPER": line}
    broker = _live_broker(env, armed=True)
    assert isinstance(broker, WebullBroker)
    assert broker._endpoint == DEFAULT_ENDPOINT


def test_a_legacy_webull_key_was_read_for_paper_trading():
    """The mistake this rename fixes: before §11.1, `webull_credentials` read
    the PLAIN names, so a key meant for something else -- or a stale name left
    over from an earlier `.env` -- could silently arm the paper venue. Setting
    only the legacy plain names, with none of the `_PAPER` names present, must
    build nothing."""
    legacy_only = {"WEBULL_APP_KEY": "k", "WEBULL_APP_SECRET": "s",
                   "WEBULL_ACCOUNT_ID": "a"}
    assert webull_credentials(legacy_only) is None

    from tbot.app import _live_broker
    assert _live_broker(legacy_only, armed=True) is None
