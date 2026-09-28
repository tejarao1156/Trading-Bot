"""The parallel ``_LIVE`` credential reader (design RM-E, row I27).

The live reader must read exactly three names and nothing else: no paper name,
no data name, no legacy plain name, and -- because the live row "reads no
``WEBULL_ENDPOINT_*`` variable" -- no endpoint or region from a file. The paper
reader must never read a live name. Every value here is an obvious fake.
"""
import pytest

from tbot.broker.base import BrokerError
from tbot.broker.webull import (
    DEFAULT_REGION,
    LIVE_ACCOUNT_ID_ENV,
    LIVE_APP_KEY_ENV,
    LIVE_APP_SECRET_ENV,
    LIVE_ENDPOINT,
    LIVE_ENDPOINTS,
    LIVE_VENUE_LABEL,
    WebullBroker,
    webull_credentials,
    webull_live_credentials,
)

LIVE_ENV = {LIVE_APP_KEY_ENV: "fake-live-key", LIVE_APP_SECRET_ENV: "fake-live-secret",
            LIVE_ACCOUNT_ID_ENV: "FAKE-LIVE-ACC"}


def test_the_live_names_are_the_ones_the_money_module_writes():
    from tbot import money
    assert (LIVE_APP_KEY_ENV, LIVE_APP_SECRET_ENV, LIVE_ACCOUNT_ID_ENV) == \
        money.LIVE_CREDENTIAL_NAMES


def test_the_live_reader_read_a_paper_or_data_name():
    others = {
        "WEBULL_APP_KEY_PAPER": "k", "WEBULL_APP_SECRET_PAPER": "s",
        "WEBULL_ACCOUNT_ID_PAPER": "a",
        "WEBULL_DATA_APP_KEY": "k", "WEBULL_DATA_APP_SECRET": "s",
        "WEBULL_APP_KEY": "k", "WEBULL_APP_SECRET": "s", "WEBULL_ACCOUNT_ID": "a",
    }
    assert webull_live_credentials(others) is None


PAIRS = [(LIVE_APP_KEY_ENV, "WEBULL_APP_KEY_PAPER"),
         (LIVE_APP_SECRET_ENV, "WEBULL_APP_SECRET_PAPER"),
         (LIVE_ACCOUNT_ID_ENV, "WEBULL_ACCOUNT_ID_PAPER")]


@pytest.mark.parametrize("live_name,paper_name", PAIRS)
def test_a_mixed_live_and_paper_set_built_a_live_credential(live_name, paper_name):
    """Two live names plus the third supplied by its paper twin (or the reverse
    for the paper reader) must build nothing, whichever field is the odd one."""
    live_mixed = {k: v for k, v in LIVE_ENV.items() if k != live_name}
    live_mixed[paper_name] = "from-the-paper-slot"
    assert webull_live_credentials(live_mixed) is None

    paper_env = {p: "p" for _, p in PAIRS if p != paper_name}
    paper_env[live_name] = "from-the-live-slot"
    assert webull_credentials(paper_env) is None


def test_the_paper_reader_read_a_live_name():
    assert webull_credentials(dict(LIVE_ENV)) is None


@pytest.mark.parametrize("missing", [LIVE_APP_KEY_ENV, LIVE_APP_SECRET_ENV,
                                     LIVE_ACCOUNT_ID_ENV])
@pytest.mark.parametrize("blank", [None, "", "   "])
def test_a_partial_live_set_built_a_credential(missing, blank):
    env = dict(LIVE_ENV)
    if blank is None:
        del env[missing]
    else:
        env[missing] = blank
    assert webull_live_credentials(env) is None


def test_the_live_reader_strips_and_returns_the_pinned_host():
    env = {k: f"  {v}  " for k, v in LIVE_ENV.items()}
    creds = webull_live_credentials(env)
    assert creds == {"app_key": "fake-live-key", "app_secret": "fake-live-secret",
                     "account_id": "FAKE-LIVE-ACC", "endpoint": LIVE_ENDPOINT,
                     "region": DEFAULT_REGION}


@pytest.mark.parametrize("name", ["WEBULL_ENDPOINT_LIVE", "WEBULL_ENDPOINT",
                                  "WEBULL_ENDPOINT_PAPER", "WEBULL_REGION_LIVE",
                                  "WEBULL_REGION_PAPER"])
def test_a_file_pointed_the_live_reader_at_another_host(name):
    env = {**LIVE_ENV, name: "evil.example.com"}
    creds = webull_live_credentials(env)
    assert creds["endpoint"] == LIVE_ENDPOINT
    assert creds["region"] == DEFAULT_REGION


def test_the_live_credentials_build_only_with_the_live_keywords():
    creds = webull_live_credentials(dict(LIVE_ENV))
    with pytest.raises(BrokerError):
        WebullBroker(**creds)                       # the paper defaults refuse
    live = WebullBroker(**creds, allowed_endpoints=LIVE_ENDPOINTS,
                        venue_label=LIVE_VENUE_LABEL)
    assert live._endpoint == LIVE_ENDPOINT
    assert live.venue == LIVE_VENUE_LABEL


def test_the_live_reader_never_mutates_or_logs(caplog):
    env = dict(LIVE_ENV)
    before = dict(env)
    with caplog.at_level("DEBUG"):
        webull_live_credentials(env)
    assert env == before
    for value in LIVE_ENV.values():
        assert value not in caplog.text
