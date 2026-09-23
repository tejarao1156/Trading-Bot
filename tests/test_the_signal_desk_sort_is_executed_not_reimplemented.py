"""The signal desk's order of consideration, executed rather than re-derived.

`tests/test_rank_by_expectancy.py` guarded this ordering with a local copy of
the formula and a search of the source text. Neither calls `propose`, so the
blind audit of 2026-09-22 swapped the key at both sort sites in `tbot.app`'s
proposer to `(_round_trip_cost, _hit_rate_needed)` -- cheapest round trip
first -- and the full suite stayed green. A test that re-implements what it
guards passes against any implementation, including the wrong one.

The order matters because the engine walks intents in the order they arrive:
with `max_concurrent_positions = 1` in prod the first to clear the eighteen
rules is the only trade of the cycle. Measured on the recorded book,
2026-09-16: the cheapest affordable contract was delta 0.017 at a $2 round
trip and a delta 0.072 contract cost $5.38. Cost-first sends the 0.017 to the
venue; it needs to win ~82% of the time to break even, the 0.072 ~69%.

There are two sort sites and each is reached on different cycles:

* the one right after the desk runs, which alone decides the order on the three
  early returns (no thesis, an empty funnel, nothing cleared the entry
  constraints) -- on a quiet tape, most cycles;
* the one at the end, over the news path's intents and the desk's together.

Each test below drives the real proposer from `_make_proposer` and injects the
desk's candidates in the WRONG order, so a missing sort fails as surely as an
inverted one. Nothing here computes a hit rate itself.
"""
from __future__ import annotations

import datetime as dt

import pytest
from test_entry_selection import DAY, TS, _book, _cluster
from test_entry_selection import _quote as _book_quote

import tbot.app as app
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.engine import CycleResult
from tbot.ops.health import Level
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.web.api import DashboardState

NOW = dt.datetime(2026, 9, 8, 14, 30, tzinfo=dt.UTC)      # 10:30 ET, a full session
EXPIRY = dt.date(2026, 9, 18)


def _intent(strike: float, *, delta: float | None, bid: float, ask: float,
            theta: float | None) -> OrderIntent:
    """One long call, one contract, as the desk would hand it over."""
    q = OptionQuote(
        occ_symbol=f"TSLA{EXPIRY:%y%m%d}C{int(strike * 1000):08d}",
        root="TSLA", expiry=EXPIRY, right="C", strike=strike,
        bid=bid, ask=ask, bid_size=50, ask_size=50, last=(bid + ask) / 2,
        volume=9000.0, open_interest=2000.0, iv=0.45, delta=delta,
        gamma=0.01, theta=theta, vega=0.20)
    return OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                       limit_price=ask, meta={"carried_by": "momentum"})


def _cheap_and_dead() -> OrderIntent:
    # $2.00 of spread + $0.15 of decay over the 2-hour hold, delta 0.017.
    return _intent(420.0, delta=0.017, bid=0.10, ask=0.12, theta=-0.005)


def _dearer_and_live() -> OrderIntent:
    # $5.00 of spread + $0.37 of decay ($5.37): the "$5.38" contract, delta 0.072.
    return _intent(400.0, delta=0.072, bid=0.50, ask=0.55, theta=-0.012)


def _sym(intent: OrderIntent) -> str:
    return intent.legs[0].quote.occ_symbol


def _desk_returns(monkeypatch, intents: list[OrderIntent]) -> None:
    """Stand in for `propose_signal_desk` at the name `propose` calls."""
    monkeypatch.setattr(
        app, "propose_signal_desk",
        lambda **kw: (list(intents), "signal desk: injected for this test"))


def _quiet_cycle(monkeypatch, desk: list[OrderIntent]):
    """No news, no chain: the `best_reading is None` early return."""
    _desk_returns(monkeypatch, desk)
    cfg = load_config({})
    state = DashboardState(config=cfg)
    snapshot = ChainSnapshot(source="cboe_delayed", snapshot_ts=NOW,
                             ingest_ts=NOW, spot=356.55, quotes=[],
                             publisher_stamped=True)
    result = CycleResult(at=NOW, level=Level.L4_FULL, market_open=True)
    out = app._make_proposer(cfg, state)(snapshot, [], result)
    return out, state


def test_on_a_no_thesis_cycle_the_desk_offers_the_live_contract_first(monkeypatch):
    """The sort right after the desk, which alone orders the early returns.

    The mutation that survived the audit -- the key swapped to cost first, or
    the sort deleted -- puts the 0.017-delta contract in front here.
    """
    cheap, dear = _cheap_and_dead(), _dearer_and_live()
    # The premise, read off the objects rather than recomputed: the dead
    # contract is the cheaper round trip and the smaller delta, so a
    # cost-first key and the payoff-aware key disagree on this pair.
    assert cheap.round_trip_friction() < dear.round_trip_friction()
    assert abs(cheap.legs[0].quote.delta) < abs(dear.legs[0].quote.delta)

    # The premise probe is the news path's own ranking call. `signals_at` used
    # to serve here (it was written only by the final publish), but `propose`
    # now clears the signals and stamps them with this cycle before any early
    # return, so a stamp no longer says which return was taken.
    ranked: list = []
    monkeypatch.setattr(app, "rank_contracts",
                        lambda *a, **kw: ranked.append(1) or [])

    out, _state = _quiet_cycle(monkeypatch, [cheap, dear])

    assert not ranked, (
        "premise: this cycle must take an early return, not the news path's "
        "final sort, or it is not testing the first sort site")
    assert [_sym(i) for i in out] == [_sym(dear), _sym(cheap)], (
        "the desk's candidates reached the engine cheapest-first: the "
        "near-zero-delta contract would take the only slot")
    # A sort adds and removes nothing.
    assert {id(i) for i in out} == {id(cheap), id(dear)}


def test_a_high_delta_contract_that_costs_too_much_is_not_offered_first(
        monkeypatch):
    """Requirement zero, the other direction: this is not "delta descending".

    Delta 0.072 at a $60 round trip must win ~259% of the time; the $2
    delta-0.017 contract ~82%. The payoff-aware sort keeps the cheap one in
    front here, so the fix above cannot be satisfied by a key that simply
    prefers delta and would send a hopeless wide-spread contract first.
    """
    cheap = _cheap_and_dead()
    wide = _intent(400.0, delta=0.072, bid=0.50, ask=1.10, theta=-0.012)
    out, _state = _quiet_cycle(monkeypatch, [wide, cheap])
    assert [_sym(i) for i in out] == [_sym(cheap), _sym(wide)]


def test_a_desk_candidate_with_no_delta_is_offered_last_not_first(monkeypatch):
    """Unknown is not the favourable value -- executed, not grepped.

    Two contracts with no delta cannot be ranked on payoff at all; they sort
    behind every rankable one, and among themselves the round-trip cost
    tie-break puts the cheaper in front rather than leaving list order.
    """
    live = _dearer_and_live()
    blind_dear = _intent(410.0, delta=None, bid=0.50, ask=0.60, theta=-0.01)
    blind_cheap = _intent(415.0, delta=None, bid=0.10, ask=0.11, theta=-0.01)
    out, _state = _quiet_cycle(monkeypatch, [blind_dear, blind_cheap, live])
    assert [_sym(i) for i in out] == [_sym(live), _sym(blind_cheap),
                                      _sym(blind_dear)]


def test_on_a_news_cycle_the_final_sort_offers_the_live_desk_contract_first(
        monkeypatch):
    """The second sort site: news intents and the desk's, ordered together.

    A bearish four-outlet recall story over a built chain the news path can
    score, so `propose` runs to its last line. The desk's pair is injected in
    the wrong order inside a list whose own `sort` does nothing, which defeats
    the FIRST sort for this test only: a regression confined to the final sort
    cannot hide behind a correct first one.
    """
    cheap, dear = _cheap_and_dead(), _dearer_and_live()

    class _Unsorted(list):
        def sort(self, *a, **kw):
            return None

    monkeypatch.setattr(
        app, "propose_signal_desk",
        lambda **kw: (_Unsorted([cheap, dear]),
                      "signal desk: injected for this test"))

    near = DAY + dt.timedelta(days=8)
    far = DAY + dt.timedelta(days=15)
    quotes = _book((near, 0.43), (far, 0.43),
                   buy=[_book_quote(385.0, "P", near, bid=1.48, ask=1.52,
                                    delta=-0.25, theta=-0.19)])
    cfg = load_config(env={})
    state = DashboardState(config=cfg)
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=TS, ingest_ts=TS,
                         spot=400.0, quotes=quotes, publisher_stamped=True)
    result = CycleResult(at=TS, level=Level.L4_FULL, market_open=True)
    # Premise probe: the news path's own ranking call, passed through. Every
    # cycle now stamps `signals_at`, so the stamp cannot tell a run to the last
    # line from an early return.
    ranked: list = []
    real_rank = app.rank_contracts

    def _rank(*a, **kw):
        ranked.append(1)
        return real_rank(*a, **kw)

    monkeypatch.setattr(app, "rank_contracts", _rank)
    out = app._make_proposer(cfg, state)(snap, [_cluster()], result)

    assert ranked, (
        f"premise: the news path must reach its final sort; the cycle "
        f"recorded {result.errors}")
    syms = [_sym(i) for i in out]
    assert _sym(dear) in syms and _sym(cheap) in syms, syms
    assert syms.index(_sym(dear)) < syms.index(_sym(cheap)), (
        f"the final sort offered the near-zero-delta desk contract first: "
        f"{syms}")


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_the_early_return_order_does_not_depend_on_the_order_the_desk_lists(
        monkeypatch, order):
    """Both input orders, one output: the sort decides, not the desk's list."""
    pair = [_cheap_and_dead(), _dearer_and_live()]
    desk = [pair[order[0]], pair[order[1]]]
    out, _state = _quiet_cycle(monkeypatch, desk)
    assert [_sym(i) for i in out] == [_sym(pair[1]), _sym(pair[0])]
