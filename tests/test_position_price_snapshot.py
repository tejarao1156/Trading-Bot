"""The per-cycle position price snapshot (``position_price_snapshot``).

RECORD ONLY: before this table there was no stored price between a position's entry and its exit
-- ``Position`` carries no bid/ask/mark field and the engine's own high-water-mark state lived in
memory, lost on every restart -- only the entry, the exit and the peak recorded at exit time, so
"what if the exit rule had been different" could never be answered with confidence.
``Engine._record_position_price_snapshot``
writes one row per held lot per cycle, off the exact ``quote``/``mark`` the real exit decision for
that lot used -- from inside ``Engine._run_exits``'s own per-position loop (mirrors
``tests/test_exit_arms_engine.py``'s ``Rig``, trimmed to this one table).

These tests drive ``Engine._run_exits`` directly, the same way ``test_exit_arms_engine.py`` does,
and read ``position_price_snapshot`` back from a real sqlite ledger.
"""
from __future__ import annotations

import datetime as dt

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.position_price_snapshot import record_snapshot
from tests.test_risk_rules import quote as make_quote

D0 = dt.datetime(2026, 10, 28, 10, 0, tzinfo=ET)
OCC = "TSLA261030P00335000"
EXPIRY = dt.date(2026, 10, 30)


def _ladder(at: dt.datetime = D0) -> CapabilityLadder:
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    utc = at.astimezone(dt.UTC)
    r.get("chain").record_success(utc, content_ts=utc)
    lad = CapabilityLadder(r)
    lad.evaluate(at, market_open=True)
    return lad


def _quote(bid: float, ask: float, *, occ: str = OCC):
    return make_quote(occ_symbol=occ, expiry=EXPIRY, strike=335.0, right="P",
                      bid=bid, ask=ask, delta=-0.30, theta=-0.02)


def _snap(q, at: dt.datetime, spot: float | None) -> ChainSnapshot:
    return ChainSnapshot(source="webull_chain", snapshot_ts=at, ingest_ts=at,
                         spot=spot, quotes=[q], publisher_stamped=True)


class Rig:
    """One engine over one portfolio and one ledger, driven a cycle at a time --
    trimmed from ``test_exit_arms_engine.py``'s ``Rig`` to just the price snapshot."""

    def __init__(self, tmp_path, *, with_conn: bool = True, venue: str = "webull"):
        self.venue = venue
        self.pf = Portfolio(starting_cash=10_000.0)
        self.conn = None
        if with_conn:
            self.conn = connect(tmp_path / "ledger.sqlite3")
            migrate(self.conn)
        self.broker = SimulatedBroker(clock=D0)
        self.eng = Engine(
            ladder=_ladder(), portfolio=self.pf, broker=self.broker,
            config=load_config(env={}), fetch_news=lambda now: [],
            fetch_chain=lambda now: None, propose=lambda *_: [], dry_run=True,
            exit_rules=ExitRules(), process_started_at=D0 - dt.timedelta(minutes=1),
            position_snapshot_conn=self.conn)

    def buy(self, price: float, at: dt.datetime, key: str, *, occ: str = OCC) -> None:
        self.pf.apply_fill(
            Fill(occ_symbol=occ, quantity=1, price=price, fees=0.05, filled_at=at,
                spread_at_fill=0.04, venue=self.venue),
            fill_key=key)

    def cycle(self, at: dt.datetime, bid: float, ask: float, *, spot: float | None = 335.0):
        q = _quote(bid, ask)
        if isinstance(self.broker, SimulatedBroker):
            self.broker._clock = at
        return self.eng._run_exits(at, marks={OCC: q.mid}, snapshot=_snap(q, at, spot))

    def rows(self):
        if self.conn is None:
            return []
        return self.conn.execute(
            "SELECT venue, occ_symbol, opened_at, cycle_at, bid, ask, mark"
            " FROM position_price_snapshot ORDER BY id").fetchall()


# ----------------------------------------------------------------- the writer
def test_an_open_position_got_one_snapshot_row_this_cycle(tmp_path):
    rig = Rig(tmp_path)
    rig.buy(0.95, D0, "lot1")
    rig.cycle(D0 + dt.timedelta(minutes=1), 0.90, 0.94)

    rows = rig.rows()
    assert len(rows) == 1, f"expected exactly one row, got {rows}"
    venue, occ, opened_at, cycle_at, bid, ask, mark = rows[0]
    assert venue == "webull"
    assert occ == OCC
    assert opened_at == D0.astimezone(dt.UTC).isoformat()
    assert cycle_at == (D0 + dt.timedelta(minutes=1)).astimezone(dt.UTC).isoformat()
    # The exact quote/mark the exit decision this cycle used, not a second fetch.
    assert bid == 0.90
    assert ask == 0.94
    assert mark == (0.90 + 0.94) / 2


def test_two_open_positions_each_got_their_own_row_this_cycle(tmp_path):
    other = "TSLA261030P00340000"
    rig = Rig(tmp_path)
    rig.buy(0.95, D0, "lot1")
    rig.buy(0.50, D0, "lot2", occ=other)
    q2 = _quote(0.45, 0.49, occ=other)
    at = D0 + dt.timedelta(minutes=1)
    rig.eng._run_exits(at, marks={OCC: 0.92, other: q2.mid},
                       snapshot=ChainSnapshot(
                           source="webull_chain", snapshot_ts=at, ingest_ts=at, spot=335.0,
                           quotes=[_quote(0.90, 0.94), q2], publisher_stamped=True))
    rows = rig.rows()
    assert {r[1] for r in rows} == {OCC, other}, rows
    assert len(rows) == 2


def test_no_open_position_writes_no_row(tmp_path):
    rig = Rig(tmp_path)
    rig.cycle(D0, 0.90, 0.94)
    assert rig.rows() == []


def test_a_missing_connection_writes_nothing_and_never_raises(tmp_path):
    rig = Rig(tmp_path, with_conn=False)
    rig.buy(0.95, D0, "lot1")
    # Must not raise even though there is nowhere to write to (the lab, a replay).
    rig.cycle(D0 + dt.timedelta(minutes=1), 0.90, 0.94)


def test_a_position_with_no_opened_at_writes_no_row_rather_than_a_guessed_key(tmp_path):
    """A position replayed off a ledger written before `opened_at` existed must not invent one."""
    rig = Rig(tmp_path)
    rig.buy(0.95, D0, "lot1")
    stripped = rig.pf.positions[OCC].__class__(
        **{**{f: getattr(rig.pf.positions[OCC], f)
              for f in rig.pf.positions[OCC].__dataclass_fields__},
           "opened_at": None})
    rig.pf.positions[OCC] = stripped
    rig.cycle(D0 + dt.timedelta(minutes=1), 0.90, 0.94)
    assert rig.rows() == []


# --------------------------------------------------------------- idempotency
def test_a_second_write_for_the_same_position_and_cycle_did_not_duplicate_the_row(tmp_path):
    """Section 6: every write is idempotent on a deterministic natural key. A retried or
    replayed cycle -- same position, same cycle clock -- must collapse to one row, not two."""
    rig = Rig(tmp_path)
    rig.buy(0.95, D0, "lot1")
    at = D0 + dt.timedelta(minutes=1)
    rig.cycle(at, 0.90, 0.94)
    rig.cycle(at, 0.90, 0.94)       # the SAME cycle clock, run again
    rows = rig.rows()
    assert len(rows) == 1, f"a second write for the same (position, cycle) duplicated: {rows}"


def test_the_first_observation_for_a_cycle_stands_over_a_later_retry(tmp_path):
    """The idempotent key is ON CONFLICT DO NOTHING: the first write for a cycle is never
    silently overwritten by a retry that saw a different (later-arriving) quote."""
    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    cycle_at = dt.datetime(2026, 10, 28, 14, 31, tzinfo=dt.UTC)
    opened_at = dt.datetime(2026, 10, 28, 9, 32, tzinfo=dt.UTC)
    ok1 = record_snapshot(conn, cycle_at=cycle_at, venue="webull", occ_symbol=OCC,
                          opened_at=opened_at, bid=1.10, ask=1.20, mark=1.15,
                          quote_age_s=3.0)
    ok2 = record_snapshot(conn, cycle_at=cycle_at, venue="webull", occ_symbol=OCC,
                          opened_at=opened_at, bid=1.50, ask=1.60, mark=1.55,
                          quote_age_s=9.0)
    assert ok1 and ok2, "record_snapshot must report success, not raise, on a duplicate key"
    rows = conn.execute(
        "SELECT bid, ask, mark, quote_age_s FROM position_price_snapshot"
        " WHERE occ_symbol=? AND cycle_at=?", (OCC, cycle_at.isoformat())).fetchall()
    assert len(rows) == 1
    assert tuple(rows[0]) == (1.10, 1.20, 1.15, 3.0)


def test_unknown_bid_ask_mark_are_stored_as_null_never_zero(tmp_path):
    """CLAUDE.md §2: unknown is not zero."""
    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    cycle_at = dt.datetime(2026, 10, 28, 14, 31, tzinfo=dt.UTC)
    opened_at = dt.datetime(2026, 10, 28, 9, 32, tzinfo=dt.UTC)
    assert record_snapshot(conn, cycle_at=cycle_at, venue="webull", occ_symbol=OCC,
                           opened_at=opened_at, bid=None, ask=None, mark=None,
                           quote_age_s=None)
    row = conn.execute(
        "SELECT bid, ask, mark, quote_age_s FROM position_price_snapshot"
        " WHERE occ_symbol=? AND cycle_at=?", (OCC, cycle_at.isoformat())).fetchone()
    assert tuple(row) == (None, None, None, None)


def test_a_naive_timestamp_is_refused_not_guessed(tmp_path):
    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    naive = dt.datetime(2026, 10, 28, 14, 31)   # no tzinfo
    ok = record_snapshot(conn, cycle_at=naive, venue="webull", occ_symbol=OCC,
                         opened_at=dt.datetime(2026, 10, 28, 9, 32, tzinfo=dt.UTC),
                         bid=1.0, ask=1.1, mark=1.05)
    assert ok is False
    assert conn.execute("SELECT COUNT(*) FROM position_price_snapshot").fetchone()[0] == 0
