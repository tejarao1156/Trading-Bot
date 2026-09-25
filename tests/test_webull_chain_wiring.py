"""G4 (design §6/§9/§11.3): wiring the primary chain builder into `app.build`.

Requirement zero: nothing may degrade the app. Off by default behind
`TBOT_WEBULL_CHAIN`; with the switch off the bot must behave exactly as
before this build. Every test below is named after the mistake it guards
against, and each was written before the wiring it tests (`app.py`'s
`webull_chain_armed` block, `_register_sources`'s `CHAIN_GROUP` branch, and
`get_chain`'s `attempt.age_measured` branch).

Every ``build()`` call here passes ``quotes_source=`` explicitly, a fake
reader, so the shared Webull DATA reader
(``WebullQuotes.from_env``) is never constructed from an inherited
environment -- see ``test_webull_chain_suite_isolation.py`` for why that
matters and is guarded separately.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.app import build
from tbot.data.webull_chain import SOURCE_NAME as WEBULL_CHAIN_SOURCE_NAME


class _FakeReader:
    """A `ChainReader` that answers nothing, for wiring tests, never for
    testing the chain builder's own logic (that lives in
    `test_webull_chain_builder.py`, against G2's fake)."""

    def snapshot(self, symbols):
        return {}

    def list_contracts(self, underlying, pagination_key=None):
        return None

    def stock_snapshot(self, symbol):
        return None

    def breaker_reason(self):
        return None


def _env(data_dir, **extra) -> dict[str, str]:
    return {"TBOT_DATA_DIR": str(data_dir), "TBOT_DRY_RUN": "true", **extra}


def test_an_unarmed_host_built_a_router_that_differs_from_today(tmp_path):
    """Unarmed: fetchers are exactly `[cboe, nasdaq, yahoo]`, no `webull_chain`
    in the source registry, and zero `WebullChainBuilder` construction --
    proven by never even handing `build` a fake reader that could be used to
    build one."""
    app = build(_env(tmp_path))
    try:
        names = [name for name, _ in app.dashboard.chain_router.fetchers]
        assert names == ["cboe_delayed", "nasdaq_chain", "yahoo_chain"], names
        assert WEBULL_CHAIN_SOURCE_NAME not in app.registry.sources
    finally:
        app.close()


def test_an_unarmed_host_constructed_a_chain_builder_it_never_used(
        tmp_path, monkeypatch):
    """F2.3 (WB-4 verifier N8): the test above claims 'zero `WebullChainBuilder`
    construction', but hands `build` no reader at all, so no builder could be
    constructed either way -- the claim holds vacuously. A spy WITH a reader
    present proves it for real: unarmed, `app.py`'s `webull_chain_armed`
    block must never construct a `WebullChainBuilder`, whether or not one
    could be built, because nothing downstream of it is ever wired in to use
    one.

    Mutation A1c (WB-4 verifier §2): construct the builder unconditionally
    and only guard whether it is INSERTED into the router. This test's
    predecessor could not catch that mutant (it survived); this one does,
    because the spy is constructed the instant `tbot.app.WebullChainBuilder`
    is called at all, inserted or not."""
    import tbot.app as app_module

    calls: list[object] = []

    class _SpyBuilder:
        def __init__(self, *args, **kwargs):
            calls.append((args, kwargs))

        def fetch(self, now):
            return None

    monkeypatch.setattr(app_module, "WebullChainBuilder", _SpyBuilder)
    app = build(_env(tmp_path), quotes_source=_FakeReader())
    try:
        assert calls == [], (
            f"an unarmed host constructed {len(calls)} WebullChainBuilder"
            "(s) it never uses -- a reader was available, so this is not "
            "the vacuous case test_an_unarmed_host_built_a_router_that_"
            "differs_from_today cannot distinguish from 'nothing could "
            "be built anyway'")
    finally:
        app.close()


def test_the_chain_switch_reached_nothing(tmp_path):
    """The mistake this guards: a switch that existed and did nothing. Armed
    (`TBOT_WEBULL_CHAIN=1`) with a reader available, `webull_chain` must be a
    real fetcher entry backed by a real `WebullChainBuilder` -- not merely
    present in the registry while the router never asks it.

    Distinguished from ``test_the_chain_switch_armed_without_a_reader_raised_
    source_not_due`` by the exact `SourceNotDue` message: "switched off" is
    the ONLY reason the builder itself never raises, and every other failure
    (a cold listing mid-page, no reference spot) is a real, in-progress
    builder doing real work."""
    app = build(_env(tmp_path, TBOT_WEBULL_CHAIN="1"),
               quotes_source=_FakeReader())
    try:
        fetchers = app.dashboard.chain_router.fetchers
        names = [name for name, _ in fetchers]
        assert WEBULL_CHAIN_SOURCE_NAME in names, names
        webull_fetch = dict(fetchers)[WEBULL_CHAIN_SOURCE_NAME]
        from tbot.data.chain_router import SourceNotDue

        try:
            webull_fetch(dt.datetime(2026, 9, 24, 15, 0, tzinfo=dt.UTC))
        except SourceNotDue as exc:
            assert "switched off" not in str(exc), (
                f"the switch reached nothing: {exc}")
    finally:
        app.close()


def test_the_chain_switch_armed_without_a_reader_raised_source_not_due(tmp_path):
    """Armed but no reader could be built (no data credentials, and no
    ``quotes_source`` fake supplied): the fetcher must raise `SourceNotDue`,
    never fabricate a `None` book that reads as a failure and pins the
    ladder."""
    from tbot.data.chain_router import SourceNotDue

    app = build(_env(tmp_path, TBOT_WEBULL_CHAIN="1"))
    try:
        fetchers = dict(app.dashboard.chain_router.fetchers)
        assert WEBULL_CHAIN_SOURCE_NAME in fetchers
        with pytest.raises(SourceNotDue):
            fetchers[WEBULL_CHAIN_SOURCE_NAME](dt.datetime.now(dt.UTC))
    finally:
        app.close()


def test_the_armed_router_chose_webull_by_list_position_not_measured_quality(
        tmp_path):
    """Design §9-D2 (operator's binding decision over §2's first-past-the-bar
    reading): "rank BOTH every cycle by measured quality ... No 'ask Webull
    first, fall back to Cboe' ordering." Left unset, `ChainRouter.fetch`
    (chain_router.py) returns on the FIRST fetcher that clears the bar --
    `webull_chain`, inserted at index 0 -- so `cboe_delayed` is never even
    asked as a full candidate on a cycle where Webull merely clears it,
    exactly the "choose by position in a list" defect CLAUDE.md §2 forbids
    and this design exists to remove from the primary/standby chain choice.

    Mutation: dropping the `rank_every_cycle=webull_chain_armed` argument
    from the `ChainRouter(...)` construction in `app.py` (reverting to the
    field's own default, `False`) makes this fail."""
    app = build(_env(tmp_path, TBOT_WEBULL_CHAIN="1"),
               quotes_source=_FakeReader())
    try:
        assert app.dashboard.chain_router.rank_every_cycle is True, (
            "the armed router still runs first-past-the-bar list-order "
            "selection: webull_chain wins whenever it merely clears the "
            "measured bar, and cboe_delayed is never compared that cycle")
    finally:
        app.close()


def test_an_unarmed_router_kept_first_past_the_bar(tmp_path):
    """Requirement zero: unarmed, the router must behave exactly as it did
    before this design. `rank_every_cycle` must stay at its default `False`
    so `nasdaq_chain`/`yahoo_chain` -- fallback sources meant to be asked
    rarely (chain_router.py's own `rank_every_cycle` docstring) -- are not
    turned into full candidates asked every cycle by a flag this design never
    intended for them."""
    app = build(_env(tmp_path))
    try:
        assert app.dashboard.chain_router.rank_every_cycle is False
    finally:
        app.close()


def test_an_unarmed_host_registered_no_webull_chain_health_group(tmp_path):
    """`_register_sources` must not put `cboe_delayed` in a group with a peer
    that was never registered -- `group_members` already reads "no other
    member registered" as ungrouped, but this pins the CALLER side: nothing
    here must register `webull_chain` unarmed."""
    app = build(_env(tmp_path))
    try:
        cboe = app.registry.sources["cboe_delayed"]
        assert cboe.group == "option_chain"
        assert app.registry.group_members("cboe_delayed") == []
    finally:
        app.close()


def test_an_armed_host_grouped_cboe_and_webull_for_the_ladder(tmp_path):
    """Design §2/§9-D1: with the switch on, `cboe_delayed` and `webull_chain`
    share one group, critical, so a dead one is excused by a live peer."""
    app = build(_env(tmp_path, TBOT_WEBULL_CHAIN="1"),
               quotes_source=_FakeReader())
    try:
        cboe = app.registry.sources["cboe_delayed"]
        webull = app.registry.sources[WEBULL_CHAIN_SOURCE_NAME]
        assert cboe.group == webull.group == "option_chain"
        assert webull.critical is True
        assert app.registry.group_members("cboe_delayed") == \
            [WEBULL_CHAIN_SOURCE_NAME]
    finally:
        app.close()


def test_an_ungrouped_source_was_pulled_into_the_chain_group_by_mistake(tmp_path):
    """Regression: `_register_sources` must group ONLY `cboe_delayed` (and,
    armed, `webull_chain`) -- not every member of `CHAIN_SOURCES`. Grouping
    Nasdaq or Yahoo's cross-check clients in with the primary pair would let
    an unrelated source's health excuse a dead primary, which is not what
    "no single point of failure" means here."""
    app = build(_env(tmp_path, TBOT_WEBULL_CHAIN="1"),
               quotes_source=_FakeReader())
    try:
        for name in ("nasdaq_chain", "yahoo_chain"):
            if name in app.registry.sources:
                assert app.registry.sources[name].group is None, name
    finally:
        app.close()


def _quote(strike: float = 370.0) -> object:
    from tbot.data.chain import OptionQuote

    # Cheap and near-dated on purpose: the default test build's tiny capital
    # (from `TBOT_CAPITAL`'s default, unset here) makes `affordable_cap` small
    # (measured $250 against the default 25% fraction of $1,000), and
    # `measured_quote_candidates` drops anything over it -- a $5.10 mid (the
    # `open_interest_provenance` fixture's premium) silently produced ZERO
    # candidates and made the overlay-skip guard test pass whether or not the
    # guard existed.
    return OptionQuote(
        occ_symbol=f"TSLA260925C{int(strike * 1000):08d}", root="TSLA",
        expiry=dt.date(2026, 9, 25), right="C", strike=strike,
        bid=1.00, ask=1.05, bid_size=None, ask_size=None, last=1.02,
        volume=100.0, open_interest=4000.0, iv=0.45, delta=0.45,
        gamma=0.012, theta=-0.2, vega=0.3,
    )


def test_the_overlay_asked_webull_about_its_own_book(tmp_path, monkeypatch):
    """`_measure_quotes` (the `TBOT_WEBULL_QUOTES` overlay) must return a
    `webull_chain` book untouched rather than asking the SAME shared reader
    again for contracts it already answered -- the mistake this guards is a
    doubled request count against the one rolling per-host rate budget for a
    gap that does not exist. Proven end to end through `app.engine.fetch_
    chain`, the router's `fetch` faked to hand back a `webull_chain`-sourced
    book, with the OVERLAY reader instrumented rather than the chain reader:
    a real second ask would land here."""
    from tbot.data.chain import ChainSnapshot
    from tbot.data.chain_router import ChainAttempt, ChainSelection

    now = dt.datetime(2026, 9, 24, 15, 0, tzinfo=dt.UTC)
    snap = ChainSnapshot(source=WEBULL_CHAIN_SOURCE_NAME, snapshot_ts=now,
                         ingest_ts=now, spot=372.8, quotes=[_quote()],
                         publisher_stamped=True, assumed_delay_s=0.0)

    class _SpyReader(_FakeReader):
        def __init__(self):
            self.overlay_calls = 0

        def overlays(self, symbols):
            self.overlay_calls += 1
            return {}

    spy = _SpyReader()
    app = build(_env(tmp_path, TBOT_WEBULL_QUOTES="1"), quotes_source=spy)
    try:
        selection = ChainSelection(
            snapshot=snap, chosen=WEBULL_CHAIN_SOURCE_NAME, quality=0.9,
            attempts=[ChainAttempt(name=WEBULL_CHAIN_SOURCE_NAME, ok=True,
                                   contracts=1, quotable=1, quality=0.9,
                                   age_s=5.0, age_measured=True)])
        monkeypatch.setattr(app.dashboard.chain_router, "fetch",
                            lambda now_: selection)
        out = app.engine.fetch_chain(now)
        assert out is snap, "the overlay replaced a webull_chain book it should have left alone"
        assert spy.overlay_calls == 0, "the overlay asked webull about its own book"
    finally:
        app.close()


def test_a_live_stock_print_kept_a_frozen_option_feed_healthy(tmp_path, monkeypatch):
    """Design §2: a MEASURED book's content clock is its own age, `now -
    age_s`, never `liveness_ts` (the underlying stock's separate print time).
    Mutation: reinstating the old unconditional `liveness_ts`-for-the-chosen-
    source read would make this book, whose `age_s` says 900s stale, report
    a content timestamp seconds old -- because the fake stock print here is
    live even though the option quotes are not."""
    from tbot.data.chain import ChainSnapshot
    from tbot.data.chain_router import ChainAttempt, ChainSelection

    now = dt.datetime(2026, 9, 24, 15, 0, tzinfo=dt.UTC)
    frozen_option_age_s = 900.0
    # `underlying_last_ts` (what `liveness_ts` reads) is fresh -- the stock
    # print that keeps arriving every cycle regardless of whether the option
    # batches are succeeding.
    snap = ChainSnapshot(source=WEBULL_CHAIN_SOURCE_NAME, snapshot_ts=now,
                         ingest_ts=now, spot=372.8, quotes=[_quote()],
                         publisher_stamped=True, assumed_delay_s=0.0,
                         underlying_last=372.8, underlying_last_ts=now,
                         underlying_realtime=True)

    app = build(_env(tmp_path, TBOT_WEBULL_CHAIN="1"), quotes_source=_FakeReader())
    try:
        selection = ChainSelection(
            snapshot=snap, chosen=WEBULL_CHAIN_SOURCE_NAME, quality=0.9,
            attempts=[ChainAttempt(name=WEBULL_CHAIN_SOURCE_NAME, ok=True,
                                   contracts=1, quotable=1, quality=0.9,
                                   age_s=frozen_option_age_s, age_measured=True)])
        monkeypatch.setattr(app.dashboard.chain_router, "fetch",
                            lambda now_: selection)
        app.engine.fetch_chain(now)
        health = app.registry.sources[WEBULL_CHAIN_SOURCE_NAME]
        staleness_s = (now - health.last_content_ts).total_seconds()
        assert staleness_s == pytest.approx(frozen_option_age_s, abs=1.0), (
            f"content_ts followed the live stock print ({staleness_s:.0f}s "
            f"stale) instead of the frozen option book's own measured age "
            f"({frozen_option_age_s:.0f}s)")
    finally:
        app.close()
