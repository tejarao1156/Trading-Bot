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
