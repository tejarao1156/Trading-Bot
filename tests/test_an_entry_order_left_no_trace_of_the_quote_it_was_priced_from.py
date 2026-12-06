"""RD20-4 (20 Nov 2026 rule review, G18): an entry order carried no trace of the quote it was priced from.

The cancel-versus-age check (L-C1's pass line) wants, per entry order, how old the quote was, where it
came from and which tier of the chain book it sat in. ``order_events.payload_json`` holds the intent's
``meta``, and ``meta["long_term"]`` held nine keys and none of those (the intent's own ``quote_age_s``
is an attribute, not a meta key, so it never reached the payload). Four keys are added, record only:

* ``quote_age_s``: the age the order was gated on (``ChainSnapshot.quote_age_for``), the same number the
  intent carries;
* ``quote_stamp``: when the row's answer was fetched (``OptionQuote.fetched_at``, the start of the read
  that fetched it), ISO text, ``None`` when the producer does not say;
* ``carried``: ``OptionQuote.carried`` as it is (True a copy from an earlier read, False answered in this
  read, ``None`` the source never says: unknown is not False);
* ``book_tier``: ``"hot"`` or ``"warm"`` by the contract's days to expiry against the chain builder's own
  hot band, only for the ``webull_chain`` book (the one source that has tiers); ``None`` for any other.

Nothing reads them back into a decision (the reader is the end-of-day review). They change no order,
price, size or limit: the intent is built from the same values as before.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

import tbot.app as app_module
from tbot.app import _chain_book_tier, _long_term_intents
from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.ops.health import Level
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order
from tbot.web.api import DashboardState
from tests.test_long_term_bought_whatever_direction_the_opening_drive_read import tape
from tests.test_risk_rules import quote

ASOF = dt.date(2026, 9, 8)
AT_UTC = dt.datetime(2026, 9, 8, 15, 30, tzinfo=dt.UTC)
FETCHED = dt.datetime(2026, 9, 8, 15, 29, 41, tzinfo=dt.UTC)
NEW_KEYS = {"quote_age_s", "quote_stamp", "carried", "book_tier"}


def _intent(*, dte: int, source: str, snapshot_kw: dict | None = None, **quote_kw):
    config = load_config({"TBOT_LONG_TERM_ENABLED": "true"})
    q = quote(occ_symbol="TSLA261006C00410000", expiry=ASOF + dt.timedelta(days=dte), strike=410.0,
              right="C", delta=0.35, theta=-0.42, vega=0.21, iv=0.47, bid=4.00, ask=4.10, **quote_kw)
    snapshot = ChainSnapshot(source=source, snapshot_ts=AT_UTC, ingest_ts=AT_UTC, spot=405.0,
                             quotes=[q], **(snapshot_kw or {}))
    result = CycleResult(at=AT_UTC, level=Level.L4_FULL, market_open=True)
    intents = _long_term_intents(snapshot, result, config=config, state=DashboardState(),
                                 log=LongTermLog(path=None), asof=ASOF,
                                 bar_stage=tape(ASOF, AT_UTC, 402.0))
    assert len(intents) == 1, result.errors
    return intents[0], snapshot, q


def test_an_entry_order_left_no_trace_of_the_quote_it_was_priced_from():
    intent, snapshot, q = _intent(dte=28, source="webull_chain", fetched_at=FETCHED, carried=False)
    lt = intent.meta["long_term"]
    assert set(lt) >= NEW_KEYS, f"missing: {NEW_KEYS - set(lt)}"
    assert lt["quote_age_s"] == snapshot.quote_age_for(q) == intent.quote_age_s
    assert lt["quote_stamp"] == FETCHED.isoformat()
    assert lt["carried"] is False
    assert lt["book_tier"] == "warm", "28 days out is past the 21-day hot band on paper"


def test_a_contract_inside_the_hot_band_is_hot():
    intent, _snapshot, _q = _intent(dte=16, source="webull_chain", fetched_at=FETCHED, carried=False)
    assert intent.meta["long_term"]["book_tier"] == "hot"


def test_the_hot_band_edge_is_the_builders_edge():
    """``0 <= dte <= hot_max_dte`` is hot (``webull_chain``'s own comparison): the last hot day is 21."""
    assert _chain_book_tier("webull_chain", 21, {"profile": "paper"}) == "hot"
    assert _chain_book_tier("webull_chain", 22, {"profile": "paper"}) == "warm"
    assert _chain_book_tier("webull_chain", 0, {"profile": "paper"}) == "hot"


def test_a_carried_copy_is_recorded_as_carried_with_its_own_stamp():
    """A warm row copied from an earlier read carries that read's stamp, never this cycle's."""
    earlier = FETCHED - dt.timedelta(minutes=7)
    intent, _snapshot, _q = _intent(dte=28, source="webull_chain", fetched_at=earlier, carried=True)
    lt = intent.meta["long_term"]
    assert lt["carried"] is True
    assert lt["quote_stamp"] == earlier.isoformat()


def test_a_source_that_never_says_is_recorded_as_unknown_not_fresh():
    """Unknown is not zero: a Cboe book has no fetched-at, no carried flag and no tiers."""
    intent, _snapshot, _q = _intent(dte=28, source="cboe")
    lt = intent.meta["long_term"]
    assert lt["quote_stamp"] is None
    assert lt["carried"] is None, "a source that never says was read as 'not carried'"
    assert lt["book_tier"] is None, "a book with no tiers was filed under one"
    assert isinstance(lt["quote_age_s"], float)


def test_a_prod_profile_reads_the_prod_hot_band():
    """Prod keeps the dataclass's 45-day hot band, paper narrows it to 21 (``app.build``)."""
    assert _chain_book_tier("webull_chain", 30, {"profile": "prod"}) == "hot"
    assert _chain_book_tier("webull_chain", 46, {"profile": "prod"}) == "warm"
    assert _chain_book_tier("webull_chain", 30, {"profile": "paper"}) == "warm"


def test_an_unreadable_expiry_has_no_tier():
    assert _chain_book_tier("webull_chain", None, {"profile": "paper"}) is None
    assert _chain_book_tier("webull_chain", -1, {"profile": "paper"}) is None


@pytest.mark.parametrize("env,profile", [({}, "paper"), ({"TBOT_PROFILE": "prod"}, "prod")])
def test_the_tier_helper_agrees_with_the_band_the_application_builds(tmp_path, monkeypatch, env, profile):
    """The drift guard. ``book_tier`` must use the SAME hot band the chain builder is given, so a
    change to ``build``'s band that does not reach the helper fails here. Built through the real
    ``app.build`` with the chain armed, as the priority-band tests do."""
    from tests.test_webull_chain_priority_band import _band_given_to_the_builder

    band = _band_given_to_the_builder(tmp_path, monkeypatch, **env)
    cfg = {"profile": profile}
    assert _chain_book_tier("webull_chain", band.hot_max_dte, cfg) == "hot"
    assert _chain_book_tier("webull_chain", band.hot_max_dte + 1, cfg) == "warm"


def test_the_new_keys_reach_the_order_payload_the_review_reads(tmp_path):
    """``order_events.payload_json`` is where the review reads them from: through ``record_order``, the
    live writer."""
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    intent, _snapshot, q = _intent(dte=28, source="webull_chain", fetched_at=FETCHED, carried=False)
    record_order(conn, PlacedOrder(
        order_id="lt-1", idempotency_key="k1", status=OrderStatus.FILLED, intent=intent,
        submitted_at=AT_UTC, venue="webull",
        fills=[Fill(occ_symbol=q.occ_symbol, quantity=1, price=4.10, fees=0.05, filled_at=AT_UTC,
                    spread_at_fill=0.1, venue="webull")]))
    payload = conn.execute("SELECT payload_json FROM order_events WHERE order_id = 'lt-1'").fetchone()[0]
    lt = json.loads(payload)["meta"]["long_term"]
    assert set(lt) >= NEW_KEYS
    assert lt["quote_stamp"] == FETCHED.isoformat() and lt["book_tier"] == "warm"
    conn.close()


def test_the_intent_is_priced_as_before():
    """Record only: the limit, the quantity, the target and the gate age are what they were."""
    intent, snapshot, q = _intent(dte=28, source="webull_chain", fetched_at=FETCHED, carried=False)
    assert intent.limit_price == q.ask
    assert intent.quantity == 1
    assert intent.quote_age_s == snapshot.quote_age_for(q)
    assert app_module._long_term_intents is _long_term_intents


def test_an_unstamped_quote_was_recorded_as_zero_seconds_old():
    """Verifier note 2 (21 Nov 2026): every fixture above has a gate age of 0.0, so a test that compares the
    meta age with the intent's age cannot tell a real age from zero (four mutants survived: the meta age always
    0.0, an unstamped quote recorded as 0.0, an unstamped quote read as 0.0 in the intent R9 gates on). A book
    that never stamps its rows is read at its DECLARED delay (``publisher_stamped=False``,
    ``assumed_delay_s=900.0``), so the age the order was gated on is 900 s, and that is what the order must say."""
    intent, snapshot, q = _intent(dte=28, source="webull_chain", fetched_at=FETCHED, carried=False,
                                  snapshot_kw={"publisher_stamped": False, "assumed_delay_s": 900.0})
    gate_age = snapshot.quote_age_for(q)
    assert gate_age == 900.0, "the premise: an unstamped book is gated at its declared delay"
    assert intent.quote_age_s == 900.0, "the intent R9 gates on read an unstamped quote as fresh"
    assert intent.meta["long_term"]["quote_age_s"] == 900.0, "the order recorded a 900 s old quote as fresh"
    # the same book, stamped: a real, non-zero age (the stamp is 37 s before the snapshot)
    stamped, snap2, q2 = _intent(dte=28, source="webull_chain", fetched_at=FETCHED, carried=False,
                                 quoted_at=AT_UTC - dt.timedelta(seconds=37))
    assert snap2.quote_age_for(q2) == 37.0
    assert stamped.quote_age_s == stamped.meta["long_term"]["quote_age_s"] == 37.0


def test_an_unstamped_quote_was_recorded_with_a_zero_age():
    """The residual of verifier note 2 (re-verification R2): the case above uses a quote that HAS a
    ``fetched_at`` on an unstamped book. A Cboe, Nasdaq or Yahoo quote has no ``fetched_at`` at all, on a
    book read at its declared delay: both the intent R9 gates on and the order's record must carry that
    delay (900 s), not zero (mutants RD-a, RD-b and RD-b2 survived without this pairing)."""
    intent, snapshot, q = _intent(dte=28, source="cboe",
                                  snapshot_kw={"publisher_stamped": False, "assumed_delay_s": 900.0})
    assert q.fetched_at is None, "the premise: this quote carries no fetched-at of its own"
    assert snapshot.quote_age_for(q) == 900.0
    assert intent.quote_age_s == 900.0, "the intent R9 gates on read a delayed quote as fresh"
    assert intent.meta["long_term"]["quote_age_s"] == 900.0, "the order recorded a 900 s old quote as fresh"
    assert intent.meta["long_term"]["quote_stamp"] is None
