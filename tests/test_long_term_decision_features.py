"""`long_term`'s own decision-time reading, in its own table (SEGREGATION Group E step 6,
11 Nov 2026; the capture itself designed in
`docs/audit/research/long-term-decision-features-2026-11-11.md`).

The operator's own words: "whatever we are having it for shadow trading, can you have everything
for paper trading as well... get as many details as possible from paper trade as well."
`shadow_decision_features` has `od_*`/`mr_*`/`ss_*` columns for the three shadow proposers and
nothing for `long_term`: its rows there carried `volume`/`open_interest` and NULL everywhere
else, because `_long_term_intents` handed the writer no reading. Two changes, each tested here:

* `_long_term_intents` now attaches `meta["long_term"]` -- every value already computed in that
  function, surfaced, nothing new derived;
* the writer sends a `long_term` candidate's reading to `long_term_decision_features`, its own
  table with plainly-named columns, never to the shared `shadow_decision_features` (which gains
  no `long_term` column at all).

Mutation-test: delete the `"long_term"` key from `_long_term_intents`'s `meta`, or one `lt_*`
line from `decision_features`, and this file fails.
"""
from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.app import _long_term_intents
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.engine import CycleResult
from tbot.learning.shadow import decision_features, record_forward_cycle
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.rules import RiskDecision
from tbot.storage.db import connect, migrate
from tbot.web.api import DashboardState
from tests.test_long_term_bought_whatever_direction_the_opening_drive_read import tape
from tests.test_risk_rules import quote

ASOF = dt.date(2026, 9, 8)
AT_UTC = dt.datetime(2026, 9, 8, 15, 30, tzinfo=dt.UTC)
AT = dt.datetime(2026, 11, 9, 10, 0, tzinfo=ET)

LT_KEYS = ("lt_direction", "lt_dte", "lt_target_dte", "lt_delta", "lt_cost",
           "lt_spread_fraction", "lt_fires_today", "lt_fires_cap", "lt_why",
           "lt_quote_age_s", "lt_underlying_age_s")
PLAIN_COLUMNS = ("direction", "dte", "target_dte", "delta", "cost", "spread_fraction",
                 "fires_today", "fires_cap", "volume", "open_interest", "why",
                 "quote_age_s", "underlying_age_s")


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "tbot.sqlite3")
    migrate(c)
    yield c
    c.close()


def _opt(**overrides) -> OptionQuote:
    base = dict(occ_symbol="TSLA261211C00420000", root="TSLA", expiry=dt.date(2026, 12, 11),
                right="C", strike=420.0, bid=9.0, ask=9.1, bid_size=10.0, ask_size=10.0,
                last=9.05, volume=321.0, open_interest=4567.0, iv=0.5, delta=0.4, gamma=0.02,
                theta=-0.05, vega=0.1)
    base.update(overrides)
    return OptionQuote(**base)


# ------------------------------------------------------------------ the proposer's own meta


def test_long_term_intents_attaches_its_own_reading_to_the_intent_meta():
    config = load_config({"TBOT_LONG_TERM_ENABLED": "true"})
    q = quote(occ_symbol="TSLA261006C00410000", expiry=ASOF + dt.timedelta(days=28),
              strike=410.0, right="C", delta=0.35, theta=-0.42, vega=0.21, iv=0.47,
              bid=4.00, ask=4.10)
    snapshot = ChainSnapshot(source="cboe", snapshot_ts=AT_UTC, ingest_ts=AT_UTC, spot=405.0,
                             quotes=[q])
    result = CycleResult(at=AT_UTC, level=Level.L4_FULL, market_open=True)
    state = DashboardState()

    # SEGREGATION Group B (11 Nov 2026): `long_term`'s own read of the one-minute tape, never the
    # opening drive's reading, decides the direction.
    intents = _long_term_intents(snapshot, result, config=config, state=state,
                                 log=LongTermLog(path=None), asof=ASOF,
                                 bar_stage=tape(ASOF, AT_UTC, 402.0))

    assert len(intents) == 1, result.errors
    intent = intents[0]
    lt = intent.meta.get("long_term")
    assert lt is not None, "long_term handed the feature writer no reading"
    assert set(lt) == {"direction", "dte", "target_dte", "delta", "cost", "spread_fraction",
                       "fires_today", "fires_cap", "why",
                       # RD20-4 (20 Nov 2026): what the order was priced from, record only
                       # (`tests/test_an_entry_order_left_no_trace_of_the_quote_it_was_priced_from.py`).
                       "quote_age_s", "quote_stamp", "carried", "book_tier",
                       # LONG-TERM-ENTRY-RECORD (24 Nov 2026): what the market looked like at this buy (the gap, the
                       # climb, the needed move, the IV context and a copy of three other readings), record only.
                       # `long_term_decision_features` does NOT read it (v1: the order payload only), so `decision_features`
                       # and the table stay as they were; 13 keys became 14 with the switch at its shipped default.
                       "entry_record"}
    assert lt["direction"] == "up"
    assert lt["dte"] == 28
    assert lt["target_dte"] == int(config["long_term_target_dte"])
    assert lt["delta"] == q.delta
    assert lt["cost"] == pytest.approx(410.0)
    assert lt["spread_fraction"] == q.spread_fraction
    assert lt["fires_today"] == 0
    assert lt["fires_cap"] == int(config["long_term_max_fires_per_day"])
    # STRATEGY-DATA-MAXIMAL-CAPTURE (13 Nov 2026): `why` is `LongTermDirection.why`, this
    # strategy's own reasoning sentence for `direction` -- a non-empty string whenever a
    # direction fired, never fabricated. `underlying_age_s` is NOT duplicated inside
    # `meta["long_term"]`: it lives on the real `OrderIntent` itself, exactly as the opening
    # drive's own `od_underlying_age_s` reads it. RD20-4 (20 Nov 2026) does copy `quote_age_s`
    # into the meta (the intent's attribute never reached `order_events.payload_json`, which the
    # end-of-day review reads); `decision_features` still reads the intent's own attribute.
    assert isinstance(lt["why"], str) and lt["why"]
    assert isinstance(intent.quote_age_s, float)
    assert isinstance(intent.underlying_age_s, float)


# ------------------------------------------------------------------ the flattening


def test_decision_features_reads_every_long_term_key():
    meta = {"long_term": {"direction": "down", "dte": 29, "target_dte": 28, "delta": -0.38,
                          "cost": 905.0, "spread_fraction": 0.011, "fires_today": 1,
                          "fires_cap": 10, "why": "-1.20% from the 420.00 open clears "
                          "long_term's own +/-0.15% threshold"}}
    out = decision_features(meta, _opt(), quote_age_s=4.5, underlying_age_s=2.25)
    assert out["lt_direction"] == "down"
    assert out["lt_dte"] == 29
    assert out["lt_target_dte"] == 28
    assert out["lt_delta"] == -0.38
    assert out["lt_cost"] == 905.0
    assert out["lt_spread_fraction"] == 0.011
    assert out["lt_fires_today"] == 1
    assert out["lt_fires_cap"] == 10
    # STRATEGY-DATA-MAXIMAL-CAPTURE (13 Nov 2026).
    assert out["lt_why"] == ("-1.20% from the 420.00 open clears long_term's own "
                             "+/-0.15% threshold")
    # `lt_quote_age_s`/`lt_underlying_age_s` read the SAME `quote_age_s`/`underlying_age_s`
    # parameters `od_quote_age_s`/`od_underlying_age_s` already read, not a second value off
    # `meta["long_term"]` -- one real `OrderIntent` has exactly one of each.
    assert out["lt_quote_age_s"] == 4.5
    assert out["lt_underlying_age_s"] == 2.25


def test_decision_features_returns_none_for_every_long_term_key_without_a_reading():
    out = decision_features({"strategy": "opening_drive"}, _opt())
    for key in LT_KEYS:
        assert key in out and out[key] is None, key


# ------------------------------------------------------------------ the table and the write


def test_long_term_decision_features_has_plain_columns_and_the_shared_table_has_none(conn):
    cols = [r[1] for r in conn.execute("PRAGMA table_info(long_term_decision_features)")]
    assert cols == ["cycle_at", "occ_symbol", "signal", "market_date", *PLAIN_COLUMNS,
                    "recorded_at"]
    shared = {r[1] for r in conn.execute("PRAGMA table_info(shadow_decision_features)")}
    assert not {c for c in shared if c.startswith("lt_")}, "the shared table grew lt_ columns"
    assert not shared & {"direction", "target_dte", "fires_today", "fires_cap"}


def _write(conn, meta: dict, q: OptionQuote | None = None, *,
          quote_age_s: float = 0.0, underlying_age_s: float = 0.0):
    q = q or _opt()
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=q.ask,
                         submitted_at=AT, meta=meta, quote_age_s=quote_age_s,
                         underlying_age_s=underlying_age_s)
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True,
                         priced_candidates=[(intent, RiskDecision(allowed=True, verdicts=[]))])
    assert record_forward_cycle(conn, result, config={}, spot=430.0, spot_source="t") == 1
    return conn.execute(
        "SELECT * FROM long_term_decision_features WHERE cycle_at = ? AND occ_symbol = ?",
        (AT.astimezone(dt.UTC).isoformat(), q.occ_symbol)).fetchone()


def test_a_long_term_candidate_writes_its_reading_to_its_own_table(conn):
    row = _write(conn, {"strategy": "long_term", "long_term": {
        "direction": "up", "dte": 32, "target_dte": 28, "delta": 0.41, "cost": 910.0,
        "spread_fraction": 0.011, "fires_today": 2, "fires_cap": 10,
        "why": "+0.62% from the 420.00 open clears long_term's own +/-0.15% threshold"}},
        quote_age_s=3.0, underlying_age_s=1.5)
    assert row is not None
    assert row["signal"] == "long_term"
    assert row["market_date"] == "2026-11-09"
    assert row["direction"] == "up"
    assert (row["dte"], row["target_dte"]) == (32, 28)
    assert row["delta"] == 0.41 and row["cost"] == 910.0 and row["spread_fraction"] == 0.011
    assert (row["fires_today"], row["fires_cap"]) == (2, 10)
    assert (row["volume"], row["open_interest"]) == (321.0, 4567.0)
    # STRATEGY-DATA-MAXIMAL-CAPTURE (13 Nov 2026): `why` round-trips verbatim, and
    # `quote_age_s`/`underlying_age_s` come off the real `OrderIntent`, not `meta["long_term"]`.
    assert row["why"] == ("+0.62% from the 420.00 open clears long_term's own "
                         "+/-0.15% threshold")
    assert row["quote_age_s"] == 3.0
    assert row["underlying_age_s"] == 1.5
    assert conn.execute("SELECT count(*) FROM shadow_decision_features").fetchone()[0] == 0


def test_an_unreadable_value_is_null_never_a_placeholder(conn):
    """Unknown is not zero (CLAUDE.md section 2): NaN, infinity, a non-number, a direction
    or a `why` that is not text is stored NULL, and an absent reading is NULL in every column.

    `quote_age_s`/`underlying_age_s` are passed as non-finite directly (STRATEGY-DATA-MAXIMAL-
    CAPTURE, 13 Nov 2026): `OrderIntent`'s own fields default to 0.0, a real, storable number,
    so this is the one case this test must force rather than merely omit, to prove a non-finite
    reading is NULL and not a silent 0.0."""
    row = _write(conn, {"strategy": "long_term", "long_term": {
        "direction": 1, "dte": math.nan, "delta": math.inf, "cost": "910",
        "spread_fraction": None, "why": 123}},
        _opt(volume_known=False, open_interest_known=False),
        quote_age_s=math.nan, underlying_age_s=math.inf)
    for col in PLAIN_COLUMNS:
        assert row[col] is None, col


def test_a_long_term_candidate_with_no_reading_still_gets_a_row_of_nulls(conn):
    # `volume`/`open_interest` come off the quote, and `quote_age_s`/`underlying_age_s` off the
    # real `OrderIntent` itself (STRATEGY-DATA-MAXIMAL-CAPTURE, 13 Nov 2026) -- both independent
    # of whether `meta["long_term"]` exists at all, unlike every other column here, which does
    # not exist without it.
    row = _write(conn, {"strategy": "long_term"}, quote_age_s=7.0, underlying_age_s=6.0)
    assert row is not None
    from_meta = [c for c in PLAIN_COLUMNS
                if c not in ("volume", "open_interest", "quote_age_s", "underlying_age_s")]
    for col in from_meta:
        assert row[col] is None, col
    assert (row["volume"], row["open_interest"]) == (321.0, 4567.0)
    assert (row["quote_age_s"], row["underlying_age_s"]) == (7.0, 6.0)


def test_a_shadow_candidate_never_writes_to_the_long_term_table(conn):
    q = _opt()
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=q.ask,
                         submitted_at=AT, meta={"strategy": "opening_drive",
                                                "long_term": {"direction": "up"}})
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True,
                         priced_candidates=[(intent, RiskDecision(allowed=True, verdicts=[]))])
    assert record_forward_cycle(conn, result, config={}, spot=430.0, spot_source="t") == 1
    assert conn.execute("SELECT count(*) FROM long_term_decision_features").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM shadow_decision_features").fetchone()[0] == 1
