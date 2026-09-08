import datetime as dt
import gzip
import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
CHAIN_GZ = FIXTURES / "tsla_chain_20260903.json.gz"

# The fixture is a real Cboe response captured 2026-09-03 13:48:11 UTC.
SNAP_ASOF = dt.date(2026, 9, 3)
SNAP_INGEST = dt.datetime(2026, 9, 3, 13, 50, 0, tzinfo=dt.UTC)


@pytest.fixture(autouse=True)
def _agent_layer_off_unless_a_test_asks(monkeypatch):
    """No test reaches OpenRouter, and no test depends on this machine's ``.env``.

    Set to an empty string rather than deleted: ``build`` calls ``load_dotenv``,
    which fills in any key that is *absent* from the environment, so a delete is
    undone from the operator's own ``.env`` and the suite would then behave
    differently on the one machine that has credentials -- constructing a live
    client, fetching the model catalogue, and putting a network call inside
    ``build``. A present-but-empty key is the switch that stays off.
    """
    monkeypatch.setenv("OPENROUTER_API_KEY", "")


@pytest.fixture(scope="session")
def chain_bytes() -> bytes:
    return gzip.open(CHAIN_GZ, "rb").read()


@pytest.fixture(scope="session")
def chain_payload(chain_bytes) -> dict:
    return json.loads(chain_bytes)


@pytest.fixture(scope="session")
def snapshot(chain_bytes):
    from tbot.data.chain import parse_cboe

    return parse_cboe(chain_bytes, ingest_ts=SNAP_INGEST, asof=SNAP_ASOF)


@pytest.fixture(autouse=True)
def _reset_learned_state():
    """Clear learned source weights between tests.

    They are process-global by design -- one bot, one set of learned weights --
    and that is right in production and wrong in a test suite, where one test
    running the learning loop would otherwise change what every later test
    measures. This was found rather than anticipated: after the calibrator was
    wired into news scoring, a test asserting a source's *prior* began seeing a
    learned weight of 0.144 instead of 0.30.
    """
    from tbot.data.news import set_learned_reliability

    set_learned_reliability(None)
    yield
    set_learned_reliability(None)
