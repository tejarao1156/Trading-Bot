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
