"""The shared-host rotation was a plain dict, so every restart reset it.

`data.sources._SLOTS_TAKEN` decides which of several feeds on one host is
allowed to ask it this stage. It was a module-level dict and nothing else, so
a restart put every contended host back to slot 0 -- which is member 0, the
same member every time. Two things follow from that and only the second is an
outage.

**Warm-up.** Member *i* of *n* gets its first turn ``i * min_interval_s`` after
a restart, so the three ``api.nhtsa.gov`` recall feeds are first asked at 0s,
900s and 1800s. Until then each has neither answered nor failed, so its health
is ``Status.UNKNOWN`` -- and the capability ladder deliberately exempts
UNKNOWN, so for half an hour a third of the recall coverage is silent and
nothing looks wrong. This bound is inherent to one slot per 900 seconds and it
is asserted below rather than removed.

**Starvation.** Restart more often than ``(n - 1) * min_interval_s`` and
members 1..n-1 are never asked AT ALL -- not late, never -- because the counter
is back at zero before the second slot has ever opened. At the shipped numbers
any restart loop faster than 30 minutes does exactly that, and an unasked feed
records neither a success nor a failure, so the health panel stays quiet about
it for ever. ``ai.wybe.tbot.morning-restart`` runs daily and is safely outside
the window; a crash loop is not, and a crash loop is when it matters most.

CLAUDE.md requires naming what happens to a value across a restart. The answer
is now "it is written to disk when it moves and read back once per process",
and these tests are what fails the build if it stops being true.
"""
import datetime as dt
import json
import os

import httpx
import pytest
import respx

from tbot.config import load_config
from tbot.data import sources
from tbot.data.fetch import Fetcher
from tbot.data.sources import (
    _SLOTS_TAKEN,
    SourceSpec,
    _default_slot_state_path,
    fetch_news,
    parse_rss,
)
from tbot.ops.health import SourceRegistry

T0 = dt.datetime(2026, 9, 20, 14, 0, tzinfo=dt.UTC)

# The shipped shape of the contention: three feeds, one host, a floor far above
# the fetcher's blocking threshold, exactly like the three api.nhtsa.gov specs.
HOST_FLOOR_S = 900.0
MEMBERS = ("feed_a", "feed_b", "feed_c")

FEED = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla recalls 12,000 vehicles</title>
<pubDate>Sun, 20 Sep 2026 13:45:00 GMT</pubDate>
<link>https://example.com/a</link><guid>a1</guid></item>
</channel></rss>"""


def specs():
    return [SourceSpec(name, f"https://one.test/{name}", parse_rss,
                       expected_gap_s=86_400, min_interval_s=HOST_FLOOR_S)
            for name in MEMBERS]


@pytest.fixture
def clock(monkeypatch):
    """A wall clock that only moves when the test says so.

    The defect lives entirely in the ratio between how often the process
    restarts and how often the host's floor elapses, so the test has to hold
    that ratio. ``Fetcher._claim_slot`` reads ``time.monotonic``; nothing else
    about the path is a double.
    """
    class Clock:
        t = 1_000.0

        def tick(self, seconds: float) -> None:
            self.t += seconds

    c = Clock()
    monkeypatch.setattr("tbot.data.fetch.time.monotonic", lambda: c.t)
    return c


def _fetcher():
    """A fresh fetcher with the host's floor set, as ``app.build`` sets it."""
    registry = SourceRegistry()
    for spec in specs():
        registry.register(spec.name, expected_gap_s=spec.expected_gap_s,
                          sparse=True)
    fetcher = Fetcher(registry=registry, max_retries=0)
    fetcher.set_rate_limit("one.test", HOST_FLOOR_S)
    return fetcher


def _restart(path):
    """Everything a restart drops, and nothing it keeps.

    A new process has a new `_SLOTS_TAKEN`, a new `_LAST_ITEMS`, a new
    `_PENDING` and a fresh `Fetcher` with an empty per-host call record. The
    file at ``path`` is the one thing that crosses.
    """
    sources._SLOTS_TAKEN.clear()
    sources._LAST_ITEMS.clear()
    sources._PENDING.clear()
    sources._SLOT_STATE_LOADED = False
    sources._SLOT_STATE_PATH = path
    return _fetcher()


def _who_asked(fetcher, clock, stages, cycle_s=60.0):
    """Run whole stages and report which member actually reached the host."""
    asked = []
    with respx.mock:
        route = respx.get(url__startswith="https://one.test/").mock(
            return_value=httpx.Response(200, content=FEED))
        for _ in range(stages):
            before = route.call_count
            fetch_news(fetcher, specs(), now=T0, max_workers=3,
                       stage_deadline_s=5.0)
            if route.call_count > before:
                url = str(route.calls[-1].request.url)
                asked.append(url.rsplit("/", 1)[-1])
            clock.tick(cycle_s)
    return asked


# ------------------------------------------------------- the named defect
def test_a_restart_put_every_contended_host_back_to_member_zero(clock, tmp_path):
    """Restart faster than the host can hand out turns and two feeds starve.

    Five restarts, each after a single stage -- 60 seconds apart against a
    900-second floor, so exactly one slot exists per restart. With the counter
    in memory only, member 0 takes every one of them and members 1 and 2 are
    never asked in the whole run. With it persisted, the turn moves on.
    """
    path = str(tmp_path / "news_slot_turns.json")
    asked = []
    for _ in range(5):
        fetcher = _restart(path)
        asked += _who_asked(fetcher, clock, stages=1)

    assert len(asked) == 5, f"expected one slot per restart, got {asked}"
    assert set(asked) == set(MEMBERS), (
        f"across five restarts the host was only ever asked by {sorted(set(asked))}. "
        f"The rotation counter did not survive the restart, so every process "
        f"began at member 0 and the other feeds were never asked at all -- not "
        f"late, never. An unasked feed records neither success nor failure, so "
        f"its health stays UNKNOWN, which the capability ladder exempts.")
    assert asked[:3] == list(MEMBERS), (
        f"the rotation resumed out of order after a restart: {asked}")


def test_the_warm_up_after_a_restart_is_bounded_and_is_not_removed(clock, tmp_path):
    """The half hour that remains, stated rather than wished away.

    Persistence fixes *which* member goes first. It cannot create slots: the
    host still opens one every 900 seconds, so on a cold file the third member
    is first asked 1,800 seconds after the restart and is UNKNOWN until then.
    """
    path = str(tmp_path / "news_slot_turns.json")
    fetcher = _restart(path)
    # Thirty stages at 60s is 1,800 seconds: two slot openings after the first.
    asked = _who_asked(fetcher, clock, stages=31)

    assert asked == list(MEMBERS), (
        f"each member takes one slot and hands the turn on; got {asked}")
    assert len(asked) == 3, (
        f"1,800 seconds against a 900-second floor is three slots, not "
        f"{len(asked)} -- the bound in this test's docstring has moved")


def test_the_rotation_file_is_where_the_data_directory_is(tmp_path, monkeypatch):
    """A file stranded outside the data directory is a file nobody backs up.

    `_default_slot_state_path` mirrors ``config.DEFAULTS["data_dir"]`` and its
    ``TBOT_DATA_DIR`` override without importing config, so this asserts the
    two still agree. If the data directory moves and this does not, the
    rotation silently reverts to the in-memory behaviour above.
    """
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    assert os.path.dirname(_default_slot_state_path()) == str(tmp_path)
    assert os.path.dirname(_default_slot_state_path()) == load_config()["data_dir"]


def test_an_unreadable_rotation_file_costs_a_warm_up_and_not_a_cycle(tmp_path):
    """A cycle never raises, and corrupt state is evidence, not a crash.

    Reading it back is a convenience. Losing it costs the warm-up in the test
    above; it must never cost the stage, and the file is left on disk to be
    looked at rather than deleted.
    """
    path = tmp_path / "news_slot_turns.json"
    path.write_text("{not json at all")
    _restart(str(path))
    sources._load_slot_turns()
    assert _SLOTS_TAKEN == {}
    assert path.read_text() == "{not json at all", "the evidence was destroyed"


def test_a_count_that_is_not_a_count_is_left_out_rather_than_read_as_zero(tmp_path):
    """Unknown is not zero -- and here zero is a real, different answer.

    ``{"one.test": 0}`` means "this host has granted no slots yet". A null, a
    string or a float means the file cannot be trusted about that host, and
    reading either as 0 would invent a fact. The entry is dropped and that host
    takes the warm-up.
    """
    path = tmp_path / "news_slot_turns.json"
    path.write_text(json.dumps({"good.test": 7, "bad.test": None,
                                "worse.test": "3", "odd.test": 2.5,
                                "no.test": -1, "bool.test": True}))
    _restart(str(path))
    sources._load_slot_turns()
    assert _SLOTS_TAKEN == {"good.test": 7}


def test_the_file_is_rewritten_in_place_rather_than_appended(clock, tmp_path):
    """Every write is idempotent on a deterministic natural key.

    The key is the netloc. A restart or a retry rewrites that host's row; it
    never adds a second one, and no temporary file is left behind.
    """
    path = tmp_path / "news_slot_turns.json"
    fetcher = _restart(str(path))
    _who_asked(fetcher, clock, stages=31)

    stored = json.loads(path.read_text())
    assert list(stored) == ["one.test"]
    assert stored["one.test"] == 3
    assert not list(tmp_path.glob("*.tmp")), "a half-written file survived"


def test_persistence_off_is_a_supported_setting_and_writes_nothing(clock, tmp_path):
    """``_SLOT_STATE_PATH = None`` is memory-only, and the suite relies on it.

    ``tests/conftest.py`` sets it for every test so that a suite run neither
    reads the operator's live rotation nor writes to ``~/.trading-bot``.
    """
    sources._SLOTS_TAKEN.clear()
    sources._LAST_ITEMS.clear()
    sources._PENDING.clear()
    sources._SLOT_STATE_LOADED = False
    sources._SLOT_STATE_PATH = None
    _who_asked(_fetcher(), clock, stages=31)

    assert _SLOTS_TAKEN["one.test"] == 3, "the rotation still has to work"
    assert not list(tmp_path.iterdir()), "a test wrote a rotation file"
