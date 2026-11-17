"""The Databento spend ceiling.

The operator's instruction was "$125 free money, be careful stop once you reach
limit". That makes every test here a test about money rather than about data,
and each is named after the specific way a budget guard gets quietly passed:
the check that runs after the socket is already open, the interrupted request
counted as free, the estimate trusted as the charge, the total cached in a
process that is not the only one spending.

``test_the_only_socket_is_behind_the_guard`` is the one that matters most. It
reads the module's own source rather than its behaviour, because every other
test here can be satisfied by a guard that a future caller simply goes around.
"""
from __future__ import annotations

import ast
import pathlib

import httpx
import pytest

from tbot.data import databento as dbmod
from tbot.data.databento import (
    FREE_ENDPOINTS,
    BudgetExceeded,
    DatabentoClient,
    DatabentoUnavailable,
    allow_databento,
    api_key,
    spent_usd,
    summarise_spend,
    timeseries_params,
)
from tbot.storage.db import connect, migrate


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


class _Recorder:
    """Stands in for the network and remembers whether it was reached."""

    def __init__(self, cost=1.0, body=b"x" * 100, fail=False):
        self.cost, self.body, self.fail = cost, body, fail
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, endpoint, params):
        self.calls.append((endpoint, dict(params)))
        # A real response carries its request; `raise_for_status` needs it.
        req = httpx.Request("GET", f"https://hist.databento.com/v0/{endpoint}")
        if endpoint == "metadata.get_cost":
            return httpx.Response(200, json=self.cost, request=req)
        if endpoint in FREE_ENDPOINTS:          # metadata answers JSON, not bytes
            return httpx.Response(200, json=["OPRA.PILLAR"], request=req)
        if self.fail:
            raise httpx.ConnectTimeout("boom")
        return httpx.Response(200, content=self.body, request=req)

    @property
    def billable_calls(self):
        return [e for e, _ in self.calls if e not in FREE_ENDPOINTS]


def _client(conn, rec, *, budget=10.0, **kw):
    c = DatabentoClient(conn, budget_usd=budget, key="db-test", **kw)
    c._get = rec           # the one door, replaced wholesale
    return c


PARAMS = dict(dataset="OPRA.PILLAR", symbols="TSLA.OPT", schema="cbbo-1m",
              start="2026-09-16T13:30", end="2026-09-16T13:42",
              stype_in="parent")


# ------------------------------------------------------------ the ceiling
def test_the_ceiling_is_checked_before_the_socket_is_opened(conn):
    """A refusal that arrives after the request has been served costs money.

    The order is price it, reserve it, *then* connect. If the guard ran after
    the download the bill would already exist by the time anything refused.
    """
    rec = _Recorder(cost=50.0)
    c = _client(conn, rec, budget=10.0)
    with pytest.raises(BudgetExceeded):
        c.billable("timeseries.get_range", **PARAMS)
    assert rec.billable_calls == [], (
        "the budget was exceeded but a billable request was still issued")


def test_a_refusal_is_written_to_the_ledger_that_refused_it(conn):
    """An operator who finds the backfill stopped must be able to read why.

    Out of the same table that stopped it -- not out of a log that may have
    rotated away by the time anyone looks.
    """
    c = _client(conn, _Recorder(cost=50.0), budget=10.0)
    with pytest.raises(BudgetExceeded):
        c.billable("timeseries.get_range", **PARAMS)
    row = conn.execute("SELECT state, detail FROM databento_spend").fetchone()
    assert row["state"] == "REFUSED"
    assert "ceiling" in row["detail"]


def test_the_reservation_holds_more_than_the_estimate(conn):
    """``get_cost`` prices expected bytes; the invoice follows delivered bytes.

    Reserving exactly the estimate makes the ceiling breachable by any query
    the vendor under-prices, so the reservation carries a margin.
    """
    c = _client(conn, _Recorder(cost=2.0), budget=10.0)
    c.billable("timeseries.get_range", **PARAMS)
    row = conn.execute("SELECT estimate_usd, reserved_usd "
                       "FROM databento_spend").fetchone()
    assert row["reserved_usd"] > row["estimate_usd"]
    assert row["reserved_usd"] == pytest.approx(2.0 * dbmod.DEFAULT_MARGIN)


def test_the_ceiling_counts_what_is_already_committed(conn):
    """Three $4 requests against a $10 ceiling: the third must be refused."""
    rec = _Recorder(cost=4.0)
    c = _client(conn, rec, budget=10.0, margin=1.0)
    c.billable("timeseries.get_range", **PARAMS)
    c.billable("timeseries.get_range", **{**PARAMS, "end": "2026-09-16T13:43"})
    with pytest.raises(BudgetExceeded):
        c.billable("timeseries.get_range", **{**PARAMS, "end": "2026-09-16T13:44"})
    assert len(rec.billable_calls) == 2


# ------------------------------------------------------- unknown is not zero
def test_an_unsettled_reservation_counts_as_spent_not_as_zero(conn):
    """A request that never completed has still been served.

    Reading an in-flight row as zero is how a ceiling is passed while the
    ledger looks healthy: the process dies mid-download, the row never
    settles, and the next run believes it has the whole budget again.
    """
    conn.execute(
        "INSERT INTO databento_spend (requested_at, endpoint, fingerprint, "
        "estimate_usd, reserved_usd, state) "
        "VALUES ('2026-09-17T00:00:00Z','timeseries.get_range','abc',"
        "5.0, 6.25, 'RESERVED')")
    assert spent_usd(conn) == pytest.approx(6.25)


def test_a_failed_request_keeps_its_reservation(conn):
    """We cannot know whether the vendor served it, so we assume it did."""
    c = _client(conn, _Recorder(cost=3.0, fail=True), budget=10.0)
    with pytest.raises(httpx.ConnectTimeout):
        c.billable("timeseries.get_range", **PARAMS)
    row = conn.execute("SELECT state, reserved_usd FROM databento_spend").fetchone()
    assert row["state"] == "RESERVED"
    assert spent_usd(conn) == pytest.approx(3.0 * dbmod.DEFAULT_MARGIN)


def test_a_refused_row_is_not_counted_as_spend(conn):
    """Nothing was requested, so nothing was charged."""
    c = _client(conn, _Recorder(cost=50.0), budget=10.0)
    with pytest.raises(BudgetExceeded):
        c.billable("timeseries.get_range", **PARAMS)
    assert spent_usd(conn) == 0.0


def test_the_total_is_read_from_disk_not_cached(conn):
    """This runs from a CLI beside a live service; it is not the only spender.

    A total held in memory is wrong the moment anything else writes a row.
    """
    c = _client(conn, _Recorder(cost=1.0), budget=10.0, margin=1.0)
    c.billable("timeseries.get_range", **PARAMS)
    conn.execute(
        "INSERT INTO databento_spend (requested_at, endpoint, fingerprint, "
        "estimate_usd, reserved_usd, settled_usd, state) "
        "VALUES ('2026-09-17T00:00:00Z','timeseries.get_range','other',"
        "8.5, 8.5, 8.5, 'SETTLED')")
    with pytest.raises(BudgetExceeded):
        c.billable("timeseries.get_range", **{**PARAMS, "end": "2026-09-16T13:59"})


# ------------------------------------------------------------- accounting
def test_two_identical_requests_are_two_charges(conn):
    """The ledger must never collapse repeats.

    A UNIQUE on the fingerprint would read two real charges as one and
    under-count the bill. Not charging twice is the cache's job, upstream.
    """
    c = _client(conn, _Recorder(cost=1.0), budget=10.0, margin=1.0)
    c.billable("timeseries.get_range", **PARAMS)
    c.billable("timeseries.get_range", **PARAMS)
    n, = conn.execute("SELECT COUNT(*) FROM databento_spend").fetchone()
    assert n == 2
    assert spent_usd(conn) == pytest.approx(2.0)


def test_the_cache_makes_a_repeat_free(conn, tmp_path, monkeypatch):
    """Developing a backfill means running it more than once."""
    # A client with a cache directory checks the disk floor before it buys. This
    # test is about the cache, so the disk is stated rather than read from the
    # machine that happens to run the suite; the floor has its own tests.
    from collections import namedtuple
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr("shutil.disk_usage", lambda _p: usage(10**13, 0, 10**13))
    rec = _Recorder(cost=1.0)
    c = _client(conn, rec, budget=10.0, cache_dir=tmp_path / "c")
    first = c.billable("timeseries.get_range", **PARAMS)
    second = c.billable("timeseries.get_range", **PARAMS)
    assert first == second
    assert len(rec.billable_calls) == 1, "the cached repeat reached the network"
    n, = conn.execute("SELECT COUNT(*) FROM databento_spend").fetchone()
    assert n == 1, "a cache hit must not write a spend row"


def test_summary_counts_unsettled_against_the_budget(conn):
    c = _client(conn, _Recorder(cost=2.0, fail=True), budget=10.0)
    with pytest.raises(httpx.ConnectTimeout):
        c.billable("timeseries.get_range", **PARAMS)
    s = summarise_spend(conn, 10.0)
    assert s.reserved_usd == pytest.approx(2.5)
    assert s.spent_usd == pytest.approx(2.5)
    assert s.remaining_usd == pytest.approx(7.5)
    assert "unsettled" in s.describe()


# ------------------------------------------------------- free vs billable
def test_a_free_endpoint_reserves_nothing(conn):
    c = _client(conn, _Recorder(), budget=10.0)
    c.free("metadata.list_datasets")
    n, = conn.execute("SELECT COUNT(*) FROM databento_spend").fetchone()
    assert n == 0


def test_free_refuses_an_endpoint_that_is_not_known_to_be_free(conn):
    """An endpoint absent from the list is billable until proven otherwise."""
    c = _client(conn, _Recorder(), budget=10.0)
    with pytest.raises(ValueError, match="FREE_ENDPOINTS"):
        c.free("timeseries.get_range", **PARAMS)


def test_billable_refuses_a_free_endpoint(conn):
    c = _client(conn, _Recorder(), budget=10.0)
    with pytest.raises(ValueError, match="free"):
        c.billable("metadata.get_cost", **PARAMS)


def test_the_estimate_prices_the_query_that_is_issued(conn):
    """A ceiling enforced against a different query than the one sent is advisory.

    ``encoding`` is the one parameter ``get_cost`` does not take, so it is the
    one that could silently diverge; everything else must match exactly.
    """
    rec = _Recorder(cost=1.0)
    c = _client(conn, rec, budget=10.0)
    params = timeseries_params("OPRA.PILLAR", "TSLA.OPT", "cbbo-1m",
                               "2026-09-16T13:30Z", "2026-09-16T13:42Z",
                               stype_in="parent")
    c.billable("timeseries.get_range", **params)
    priced = next(p for e, p in rec.calls if e == "metadata.get_cost")
    sent = next(p for e, p in rec.calls if e == "timeseries.get_range")
    assert priced == {k: v for k, v in sent.items() if k != "encoding"}


# -------------------------------------------------------------- the door
def test_the_only_socket_is_behind_the_guard():
    """One function may open a connection to Databento, and the guard is in it.

    Read out of the source, because a guard that a later caller can go around
    is a guard that will eventually be gone around. Every other test in this
    file passes just as well against a module with a second, unguarded door.
    """
    src = pathlib.Path(dbmod.__file__).read_text()
    tree = ast.parse(src)
    openers = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for sub in ast.walk(node):
            if (isinstance(sub, ast.Attribute)
                    and sub.attr in ("Client", "AsyncClient", "get", "post")
                    and isinstance(sub.value, ast.Name)
                    and sub.value.id == "httpx"):
                openers.append(node.name)
    assert set(openers) == {"_get"}, (
        f"httpx is reached from {sorted(set(openers))}; every billable request "
        f"must go through the single guarded door `_get`")


def test_nothing_in_the_trading_loop_imports_this_module():
    """Historical data is 194 minutes stale; it must never price a decision.

    Measured 2026-09-17: the OPRA range ended 13:30Z against a 16:43Z clock,
    against the 900s the live chain already assumes. A cycle that read this
    would be trading on data three hours older than what it already has.
    """
    root = pathlib.Path(dbmod.__file__).resolve().parents[1]
    offenders = []
    # paper_trading/compute: long_term's own entry side, moved out of compute/ (segregation F);
    # shadow_learning/compute: the shadow strategies' own, moved out of compute/ (segregation G)
    for path in [root / "app.py", *(root / "compute").glob("*.py"),
                 *(root / "paper_trading" / "compute").glob("*.py"),
                 *(root / "shadow_learning" / "compute").glob("*.py"),
                 *(root / "strategy").glob("*.py")]:
        if path.exists() and "data.databento" in path.read_text():
            offenders.append(path.name)
    assert offenders == [], (
        f"{offenders} import the Databento client; historical data is hours "
        f"stale and cannot serve a trading decision")


# ------------------------------------------------------------- credentials
def test_arming_reads_the_environment_not_the_dotenv_file():
    """Credentials may come from a file. The switch that spends may not.

    The same property as ``webull_enabled``: a key sitting in ``.env`` must not
    be able to start spending on an unattended restart.
    """
    assert allow_databento({"TBOT_ALLOW_DATABENTO": "1"}) is True
    assert allow_databento({"TBOT_ALLOW_DATABENTO": "true"}) is True
    assert allow_databento({}) is False
    assert allow_databento({"TBOT_ALLOW_DATABENTO": "0"}) is False


def test_both_spellings_of_the_key_are_accepted():
    """The operator's file used the bare name before the conventional one."""
    assert api_key({"DATABENTO": "db-x"}) == "db-x"
    assert api_key({"DATABENTO_API_KEY": "db-y"}) == "db-y"
    assert api_key({"DATABENTO_API_KEY": "db-y", "DATABENTO": "db-x"}) == "db-y"
    assert api_key({}) is None


def test_a_missing_key_says_so_without_quoting_anything(conn):
    c = DatabentoClient(conn, budget_usd=10.0, key=None, env={})
    with pytest.raises(DatabentoUnavailable, match="DATABENTO_API_KEY"):
        c.free("metadata.list_datasets")


def test_the_budget_default_leaves_headroom_under_the_grant():
    """The grant is $125 and the instruction was to stop *before* reaching it."""
    from tbot.config import DEFAULTS
    assert DEFAULTS["databento_budget_usd"] <= 110.0


# ---------------------------------------------------------------------------
# Not about Databento. Filed here because it was found by this session's merge
# and nothing else in the suite asserts it end to end.
# ---------------------------------------------------------------------------
def test_a_recorded_decision_carries_the_venue_it_was_filled_on():
    """Without it the calibrator sets every reflection aside and learns nothing.

    `calibrate` refuses to blend a simulator's wins with a venue's losses, so a
    reflection with no venue is graded by nothing. `LearningLoop.record` did not
    take a venue and `PendingDecision` therefore always got `None`, which made
    `path_performance` permanently empty -- and `earned_confidence` reads
    exactly that dict, so every path reported "never graded" and returned its
    prior unchanged. The loop ran, recorded, resolved, and adapted nothing.

    Measured on the live service the day this was found: 6 observations,
    `path_performance` {}.
    """
    import inspect

    from tbot.learning.loop import LearningLoop

    assert "venue" in inspect.signature(LearningLoop.record).parameters, (
        "LearningLoop.record does not accept a venue, so every reflection it "
        "stores is untiered and the calibrator will set all of them aside")

    src = pathlib.Path(dbmod.__file__).resolve().parents[1] / "app.py"
    text = src.read_text()
    assert "venue=fill.venue" in text, (
        "app.py records decisions without the fill's venue; path_performance "
        "will stay empty and no path will ever earn its confidence")
