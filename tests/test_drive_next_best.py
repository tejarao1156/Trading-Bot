"""DRIVE-NEXT-BEST (13 Oct 2026): the drive buys the best contract it can ADD, and its
rich-expiry band is a dial of its own.

Two changes, both on the money path, both with nothing changed at their defaults:

* **The same contract again.** After a fill the drive re-nominated the top-delta contract it
  already held and R2 refused ``held + new > cap``: four times on 13 Oct (13:47, 13:51, 13:52,
  14:53), three of them a re-buy of a lot held at a loss, each spending the single nomination on a
  certain refusal while a second-best contract that passed everything sat unexamined
  (``docs/audit/research/funnel-replay-2026-10-13.md`` section 5, row 3). "Rank only what you can
  buy": a held contract is not a candidate for a SECOND lot of the same OCC.
* **A band of its own for the rich-expiry skip.** ``opening_drive_rich_premium_max`` (default
  0.05, the shared ``FAIR_BAND``), bounds 0.05 to 0.25, paper only. The operator has not decided
  whether to buy through a rich expiry; this is the dial and nothing else.

Every test is named after the mistake it prevents and was proved red by reinstating that
mistake (the commands and outputs are in the hand-off report).
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import json
import logging
import math
from pathlib import Path

import pytest

import tbot
from tbot.app import _no_contract_reason, build
from tbot.compute import volatility
from tbot.compute.drive_next_best import (
    EXAMPLE_ASK,
    EXAMPLE_CALENDAR_DAYS,
    EXAMPLE_CLOCK,
    EXAMPLE_IMPLIED,
    EXAMPLE_SPOT,
    EXAMPLE_STRIKE,
    drive_rich_band,
    example_reprice,
    held_contracts,
)
from tbot.compute.marketview import MarketView
from tbot.compute.opening_drive import STAGES, drive_funnel, select_contract
from tbot.compute.volatility import FAIR_BAND, Richness, VolReading
from tbot.config import (
    DEFAULTS,
    ENV_RANGES,
    PROD_CEILINGS,
    RICH_BAND_KEY,
    RICH_BAND_PROD,
    RICH_BAND_RANGES,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.risk.cost_gate import cost_gate_reading
from tbot.risk.order import AccountState
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import RuleContext, r2_max_position
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, remedy_for
from tbot.storage.config_table import BOUNDS, validate_overlay
from tbot.web import api as api_mod
from tbot.web.api import DashboardState
from tests._recorded_drive_chains import scenarios, select_kwargs
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401
from tests.legacy_cost_gate import LEGACY_COST_GATE
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON
from tests.page_harness import js, run_page
from tests.test_opening_drive import DAY, _quote, _snapshot
from tests.test_opening_drive import _reading as _read
from tests.test_quick_profit_fix_ceiling import _boot
from tests.test_risk_rules import ASOF, TRADING_TS
from tests.test_the_drive_refusal_reason_reached_the_panel import AT, _drive_lines, _propose

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
KEY = RICH_BAND_KEY
PROD = {"TBOT_PROFILE": "prod"}
NOW = dt.datetime(2026, 10, 13, 12, 0, tzinfo=dt.UTC)
EXPIRY = DAY + dt.timedelta(days=2)
LATER = DAY + dt.timedelta(days=9)


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    import os
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def test_the_code_under_test_is_this_checkout():
    """The venv is an editable install of the MAIN checkout; a worktree's pytest must import its
    own ``src``. Without this every red/green below could be a statement about another tree."""
    assert Path(tbot.__file__).resolve().is_relative_to(SRC.resolve().parent), tbot.__file__


# ============================================================================ scaffolding
def _cfg(**over) -> dict:
    """The drive's shipped paper configuration, with ``over`` laid on it."""
    return {**load_config({}), **over}


def _call(strike: float, delta: float, *, expiry: dt.date = EXPIRY, mid: float = 1.00):
    """A liquid, affordable, cost-gate-clean, slow-decaying call at ``mid`` (spread $0.02)."""
    return _quote(strike, "C", expiry, bid=round(mid - 0.01, 2), ask=round(mid + 0.01, 2),
                  delta=delta)


def _book(*quotes):
    return _snapshot(list(quotes))


def _vol(expiry: dt.date, premium: float, *, realised: float = 0.287) -> VolReading:
    """A reading whose premium over realised is exactly ``premium`` (clock 1.0)."""
    return VolReading(expiry=expiry, dte=(expiry - DAY).days, implied=realised + premium,
                      realised=realised, contracts=40)


def _pick(book, cfg, *, vols=None, held=None, **kw):
    return select_contract(book, _read("up"), asof=DAY, config=cfg, vols=vols, held=held, **kw)


# ======================================================================= the same contract
def test_the_drive_renominated_the_contract_it_already_held_and_r2_refused_it():
    """The reproduction, 13 Oct 2026: a lot of the top-delta contract is held, the drive fires
    again, and the selection names the same contract. R2 then refuses ``held + new`` over the
    cap, a certain refusal, while the second-best contract in the band would have been allowed.

    With the book's holdings handed to the selection, the second-best is nominated and R2 allows
    it; with nothing held the pick is the top, exactly as it was.
    """
    top = _call(402.0, 0.30)
    second = _call(405.0, 0.22)
    book = _book(top, second)
    cfg = _cfg()

    assert _pick(book, cfg).occ_symbol == top.occ_symbol, "the fixture's top is not the top"
    assert _pick(book, cfg, held={top.occ_symbol}).occ_symbol == second.occ_symbol

    # R2's own arithmetic on the SAME holdings: a second lot of `top` is over the cap, the
    # second-best (held cost 0) is not. This is what the drive spent its one nomination on.
    from tbot.risk.order import Leg, OrderIntent, Side

    def intent(q) -> OrderIntent:
        return OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=q.ask,
                           submitted_at=TRADING_TS, profit_target=1000.0,
                           quote_age_s=60.0, underlying_age_s=5.0)

    held_cost = 101.0
    account = AccountState(
        equity=304.64, cash=304.64 - held_cost, buying_power=203.0, account_type="margin",
        friction_spent_today=0.0, maintenance_excess=203.0, open_positions=1,
        held_cost_by_occ={top.occ_symbol: held_cost})
    ctx = RuleContext(account=account, config=_cfg(max_cost_per_contract=250.0),
                      now=TRADING_TS, asof=ASOF)
    again = r2_max_position(intent(top), ctx)
    assert not again.passed and "already" in again.detail, again
    assert r2_max_position(intent(second), ctx).passed


def test_a_held_contract_on_another_strike_excluded_the_top_candidate():
    """The counter-case: the exclusion is the contract the book HOLDS, by its OCC symbol, and
    nothing broader. A lot on another strike, another right or another expiry must not move the
    pick off the top candidate (a rule that excluded "the expiry" or "the side" of a held
    contract would have blinded the drive to a book of perfectly good alternatives)."""
    top = _call(402.0, 0.30)
    second = _call(405.0, 0.22)
    other_strike = _call(410.0, 0.15)
    other_expiry = _call(402.0, 0.30, expiry=LATER)
    put = _quote(402.0, "P", EXPIRY, bid=0.99, ask=1.01, delta=-0.30)
    book = _book(top, second, other_strike, other_expiry, put)
    cfg = _cfg()

    for held in ({other_strike.occ_symbol}, {other_expiry.occ_symbol}, {put.occ_symbol},
                 {second.occ_symbol}, {"TSLA261231C00500000"}, set(), None):
        got = _pick(book, cfg, held=held)
        assert got is not None and got.occ_symbol == top.occ_symbol, held

    # and every held contract is excluded, one after the other, down the whole ranking
    held: set[str] = set()
    order = []
    while (got := _pick(book, cfg, held=held)) is not None:
        order.append(got.occ_symbol)
        held.add(got.occ_symbol)
    assert order == [top.occ_symbol, second.occ_symbol, other_strike.occ_symbol,
                     other_expiry.occ_symbol], order


def test_the_only_candidate_being_held_was_filed_as_nothing_in_the_band():
    """When the only contract that passes every rule is the one the book already holds, the drive
    buys nothing and says so in those words: not "the lab budget", not "the delta band". The
    sentence is the funnel's own (the stages the selection ran), so it cannot disagree with it."""
    only = _call(402.0, 0.30)
    book = _book(only)
    cfg = _cfg()
    reading = _read("up")

    assert select_contract(book, reading, asof=DAY, config=cfg,
                           held={only.occ_symbol}) is None
    funnel = drive_funnel(book, reading, asof=DAY, config=cfg, held={only.occ_symbol})
    assert funnel is not None and not funnel.survivors
    assert funnel.first_zero == "held"
    held_stage = next(s for s in funnel.stages if s.stage == "held")
    assert (held_stage.reached, held_stage.removed, held_stage.left) == (1, 1, 0)
    sentence = funnel.sentence()
    assert sentence.startswith("no candidate: the only candidate is already held"), sentence
    assert only.occ_symbol in sentence, sentence

    # with nothing held there is a candidate, and the stage is a no-op in the funnel's text
    free = drive_funnel(book, reading, asof=DAY, config=cfg)
    assert free is not None and len(free.survivors) == 1 and free.first_zero is None
    assert "held" not in free._counts(skip_noops=False)

    # several held candidates are said as several
    two = _book(only, _call(405.0, 0.22))
    funnel2 = drive_funnel(two, reading, asof=DAY, config=cfg,
                           held={q.occ_symbol for q in two.quotes})
    assert "all 2 candidates are contracts the book already holds" in funnel2.sentence()


# ======================================================================== the recorded books
SUBSET = ("shipped", "front-fair", "all-rich", "tight-cost")


def _subset():
    return [s for s in scenarios() if s.vname in SUBSET]


def test_a_held_contract_changed_the_pick_by_more_than_its_own_exclusion():
    """Over the repository's own recorded books (fifteen chains, calls and puts, the volatility
    and budget variants, at the recorded ask and ten cents above it): with the old pick held, the
    selection returns exactly what it returns when that one contract is deleted from the book.
    The exclusion is that and nothing else. With a DIFFERENT contract held (the second-best, or
    one that was never a candidate) the pick is unchanged on every book."""
    n = n_changed = n_none = 0
    for s in _subset():
        kw = select_kwargs(s)
        old = select_contract(s.rec.snapshot, s.reading, **kw)
        n += 1
        if old is None:
            # nothing to hold: any held set leaves "no contract" as it was
            assert select_contract(s.rec.snapshot, s.reading, held={"TSLA990101C00001000"},
                                   **kw) is None, s.key
            continue
        peeled = dataclasses.replace(
            s.rec.snapshot, quotes=[q for q in s.rec.snapshot.quotes
                                    if q.occ_symbol != old.occ_symbol])
        want = select_contract(peeled, s.reading, **kw)
        got = select_contract(s.rec.snapshot, s.reading, held={old.occ_symbol}, **kw)
        assert (got and got.occ_symbol) == (want and want.occ_symbol), s.key
        n_changed += got is not None
        n_none += got is None
        if want is not None:
            # a contract that was never the pick, held: no change at all
            other = select_contract(s.rec.snapshot, s.reading, held={want.occ_symbol}, **kw)
            assert other is not None and other.occ_symbol == old.occ_symbol, s.key
    assert n > 100 and n_changed > 0 and n_none >= 0, (n, n_changed, n_none)


def test_the_funnel_counted_a_held_contract_the_selection_did_not_rank():
    """The funnel and the selection are one definition (``DriveFilter``): with the old pick
    held, the funnel's survivors are the selection's candidate set minus that contract, the
    ``held`` stage removed exactly one contract (the pick, which had passed every other rule),
    and its accounting closes. A funnel that forgot the stage would count the held contract as a
    survivor the selection never ranks."""
    n_bound = 0
    for s in _subset():
        kw = select_kwargs(s)
        before = drive_funnel(s.rec.snapshot, s.reading, **kw)
        old = select_contract(s.rec.snapshot, s.reading, **kw)
        if old is None:
            continue
        funnel = drive_funnel(s.rec.snapshot, s.reading, held={old.occ_symbol}, **kw)
        assert funnel is not None and before is not None, s.key
        assert [q.occ_symbol for q in funnel.survivors] == [
            q.occ_symbol for q in before.survivors if q.occ_symbol != old.occ_symbol], s.key
        held_stage = funnel.stages[-1]
        assert held_stage.stage == "held", s.key
        assert held_stage.removed == 1 and held_stage.reached == len(before.survivors), s.key
        assert held_stage.left == len(funnel.survivors), s.key
        assert (sum(st.removed for st in funnel.stages) + len(funnel.survivors)
                + funnel.unreadable) == funnel.rows == len(s.rec.snapshot.quotes), s.key
        again = select_contract(s.rec.snapshot, s.reading, held={old.occ_symbol}, **kw)
        assert (again is None) == (not funnel.survivors), s.key
        if again is None:
            assert funnel.first_zero == "held", s.key
            assert funnel.sentence().startswith("no candidate:"), s.key
            n_bound += 1
        # nothing held: the stage is in the funnel and removes nothing, and says nothing
        assert before.stages[-1].stage == "held" and before.stages[-1].removed == 0, s.key
    assert n_bound > 0, "no recorded book was left with a held contract as its only candidate"


# ======================================================================== end to end
@pytest.fixture()
def app(tmp_path):
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    # The geometry the refusal-wording tests were measured on: a $125 budget on the $1,000
    # float, the cost gate and decay horizon the 3 Sep Cboe chain was picked under.
    a.config["opening_drive_budget_share"] = 0.5
    a.config.update(LEGACY_COST_GATE)
    a.config.update(LEGACY_ENTRY_HORIZON)
    yield a
    a.close()


def _hold(app, occ: str, price: float, *, cash: float = 1000.0) -> Portfolio:
    """A book holding one lot of ``occ`` at ``price`` a share, published to the dashboard."""
    from tbot.broker.base import Fill

    book = Portfolio(starting_cash=cash)
    book.apply_fill(Fill(occ_symbol=occ, quantity=1, price=price, fees=0.0,
                         filled_at=AT, venue="simulator"), fill_key=f"held:{occ}")
    app.dashboard.portfolio = book
    return book


FRESH = AT + dt.timedelta(minutes=15)       # a book captured after the 09:30 bell


def test_the_proposer_nominated_a_contract_the_book_held_and_r2_refused_it(app, snapshot):
    """End to end, through the real proposer on the recorded 3 Sep chain. A lot of the pick is
    on the book; the drive fires again. It proposes the next-best contract, which R2 allows; it
    does NOT propose the held one (which R2 refuses for the cap, with the book's own holdings)."""
    intents, errors = _propose(app, snapshot, ingest=FRESH)
    assert intents, errors
    top = intents[0]
    top_occ = top.legs[0].quote.occ_symbol

    book = _hold(app, top_occ, top.limit_price)
    app.dashboard.opening_drive_log.days.clear()
    intents2, errors2 = _propose(app, snapshot, ingest=FRESH)
    assert intents2, errors2
    nxt = intents2[0]
    assert nxt.legs[0].quote.occ_symbol != top_occ, "the held contract was nominated again"
    assert nxt.legs[0].quote.right == "C"

    # R2 on the holdings the book really carries: the old nomination is refused, the new one is
    # allowed, under a per-position ceiling that makes a second lot of `top` the over-cap case.
    cost = top.net_debit
    ceiling = max(cost, nxt.net_debit) * 1.2
    assert cost * 2 > ceiling, "the fixture's second lot would fit; the case is vacuous"
    held = {p.occ_symbol: p.cost_basis() for p in book.open_positions}
    assert held == {top_occ: pytest.approx(cost)}
    account = AccountState(
        equity=1000.0, cash=1000.0 - cost, buying_power=1000.0 - cost, account_type="margin",
        friction_spent_today=0.0, maintenance_excess=1000.0 - cost, open_positions=1,
        held_cost_by_occ=held)
    ctx = RuleContext(account=account, config={**app.config, "max_cost_per_contract": ceiling},
                      now=TRADING_TS, asof=ASOF)
    assert not r2_max_position(top, ctx).passed
    assert r2_max_position(nxt, ctx).passed


def test_a_held_contract_on_another_strike_excluded_the_top_candidate_through_the_proposer(
        app, snapshot):
    """The counter-case through the proposer: a lot of some OTHER contract on the book leaves the
    drive's pick where it was."""
    intents, errors = _propose(app, snapshot, ingest=FRESH)
    assert intents, errors
    top_occ = intents[0].legs[0].quote.occ_symbol
    other = next(q.occ_symbol for q in snapshot.quotes
                 if q.occ_symbol != top_occ and q.right == "P")
    _hold(app, other, 1.00)
    app.dashboard.opening_drive_log.days.clear()
    intents2, errors2 = _propose(app, snapshot, ingest=FRESH)
    assert intents2 and intents2[0].legs[0].quote.occ_symbol == top_occ, errors2


def test_the_only_candidate_being_held_was_never_said_on_the_page(app, snapshot):
    """Through the proposer, with the delta band closed to exactly the contract it picks and that
    contract held: no intent, the refusal line names it as the only candidate already held, and
    the chip's own text carries the same cause."""
    intents, errors = _propose(app, snapshot, ingest=FRESH)
    assert intents, errors
    q = intents[0].legs[0].quote
    app.config["single_leg_delta_min"] = abs(q.delta) - 1e-6
    app.config["single_leg_delta_max"] = abs(q.delta) + 1e-6
    app.dashboard.opening_drive_log.days.clear()
    again, _ = _propose(app, snapshot, ingest=FRESH)
    assert [i.legs[0].quote.occ_symbol for i in again] == [q.occ_symbol], (
        "the delta band did not isolate the contract; the case below would be vacuous")

    _hold(app, q.occ_symbol, intents[0].limit_price)
    app.dashboard.opening_drive_log.days.clear()
    intents2, errors2 = _propose(app, snapshot, ingest=FRESH)
    assert intents2 == []
    lines = _drive_lines(errors2)
    assert len(lines) == 1, errors2
    assert "no candidate: the only candidate is already held" in lines[0], lines
    assert q.occ_symbol in lines[0], lines
    assert "lab budget" not in lines[0] and "delta band" not in lines[0], lines
    assert "already held" in app.dashboard.opening_drive.why


def test_a_held_contract_was_named_as_what_the_budget_refused(app, snapshot, monkeypatch):
    """A mark that carries every offered limit over the budget leaves nothing to buy, and the
    refusal names the contract the drive would have taken had the price not refused it. With the
    pick held, that is NOT the held contract."""
    with monkeypatch.context() as mp:
        mp.setattr(MarketView, "mark", _shifted_to(1.40))
        intents, errors = _propose(app, snapshot, ingest=FRESH)
    assert intents == []
    named = [e for e in _drive_lines(errors) if "is over the drive's" in e]
    assert len(named) == 1, errors
    # the contract the sentence names, read back out of it
    top_occ = next(q.occ_symbol for q in snapshot.quotes if q.occ_symbol in named[0])

    _hold(app, top_occ, 1.00)
    app.dashboard.opening_drive_log.days.clear()
    with monkeypatch.context() as mp:
        mp.setattr(MarketView, "mark", _shifted_to(1.40))
        intents2, errors2 = _propose(app, snapshot, ingest=FRESH)
    assert intents2 == []
    named2 = [e for e in _drive_lines(errors2) if "is over the drive's" in e]
    assert len(named2) == 1, errors2
    assert top_occ not in named2[0], named2[0]


def _shifted_to(value):
    from tbot.compute.freshmark import Mark

    real_mark = MarketView.mark

    def shifted(self, occ_symbol):
        m = real_mark(self, occ_symbol)
        if m is None:
            return None
        return Mark(value=value, basis="shifted", effective_age_s=0.0,
                    shift=value - m.recorded, recorded=m.recorded)
    return shifted


def test_the_held_set_was_read_from_a_different_book_than_r2s():
    """The writer and the readers, by name. ``held_contracts`` reads ``open_positions`` of the
    portfolio the dashboard holds; R2's ``held_cost_by_occ`` is built from the same
    ``open_positions`` (``Engine._account_state``). A replay of the same fills (a restart) gives
    the same set, and an unreadable book is the empty set and says so rather than raising."""
    from tbot.broker.base import Fill

    def fresh() -> Portfolio:
        book = Portfolio(starting_cash=1000.0)
        for i, occ in enumerate(("TSLA260916C00390000", "TSLA260918P00360000")):
            book.apply_fill(Fill(occ_symbol=occ, quantity=1, price=1.0, fees=0.0,
                                 filled_at=AT, venue="simulator"), fill_key=f"k{i}")
        return book

    first, replayed = fresh(), fresh()
    assert held_contracts(first) == held_contracts(replayed) == {
        "TSLA260916C00390000", "TSLA260918P00360000"}
    # a closed lot is no longer held
    first.apply_fill(Fill(occ_symbol="TSLA260916C00390000", quantity=-1, price=1.1, fees=0.0,
                          filled_at=AT, venue="simulator"), fill_key="close")
    assert held_contracts(first) == {"TSLA260918P00360000"}
    assert held_contracts(None) == frozenset()

    class Broken:
        @property
        def open_positions(self):
            raise RuntimeError("the book is being rebuilt")

    assert held_contracts(Broken()) == frozenset()

    # the source scan: the proposer asks for it, from the portfolio it was handed
    tree = ast.parse((SRC / "app.py").read_text())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "held_contracts"]
    assert len(calls) == 1, "the proposer must read the held set exactly once per cycle"


# ====================================================================== the rich-expiry band
def test_the_rich_band_default_changed_a_decision_at_its_default():
    """Nothing moves at the default. Across premiums straddling the shared line, with the key
    absent, at its default and at the shared constant itself, the drive skips exactly the expiries
    ``richness is RICH`` says (premium over 0.05), and picks exactly what it picked before the
    dial existed. The oracle is the surface's own verdict, not a copy of the comparison."""
    for premium in (-0.20, 0.0, 0.04, 0.0499, 0.05, 0.0501, 0.0600, 0.0833, 0.13, 0.30):
        reading = _vol(EXPIRY, premium)
        rich = reading.richness is Richness.RICH
        near = _call(402.0, 0.30)
        far = _call(402.0, 0.30, expiry=LATER)
        book = _book(near, far)
        vols = {EXPIRY: reading, LATER: _vol(LATER, -0.02)}
        expected = far.occ_symbol if rich else near.occ_symbol
        for cfg in (_cfg(),
                    {k: v for k, v in _cfg().items() if k != KEY},
                    _cfg(**{KEY: DEFAULTS[KEY]}),
                    _cfg(**{KEY: FAIR_BAND})):
            got = _pick(book, cfg, vols=vols)
            assert got is not None and got.occ_symbol == expected, (premium, cfg.get(KEY))
        # and the 0.05 line is the shared constant, not a second copy of it
        assert drive_rich_band(_cfg()) == FAIR_BAND == DEFAULTS[KEY] == RICH_BAND_PROD


def test_a_widened_band_bought_through_a_rich_expiry_only_up_to_its_own_line():
    """The dial itself. At 0.09 an expiry priced +8.3 over realised is bought and +9.01 is not;
    at 0.13 +12.0 is bought; the shared line is untouched. The boundary is inclusive ("up to
    +9")."""
    near = _call(402.0, 0.30)
    far = _call(402.0, 0.30, expiry=LATER)
    book = _book(near, far)

    def which(premium, band):
        vols = {EXPIRY: _vol(EXPIRY, premium), LATER: _vol(LATER, 0.0)}
        return _pick(book, _cfg(**{KEY: band}), vols=vols).occ_symbol

    assert which(0.083, 0.09) == near.occ_symbol
    assert which(0.0901, 0.09) == far.occ_symbol
    # the line itself is inside it: a premium EQUAL to the band is not over it (binary-exact
    # numbers, so that "equal" is equal in floating point: 0.375 - 0.25 is exactly 0.125)
    edge = {EXPIRY: _vol(EXPIRY, 0.125, realised=0.25), LATER: _vol(LATER, 0.0, realised=0.25)}
    assert edge[EXPIRY].premium == 0.125
    assert _pick(book, _cfg(**{KEY: 0.125}), vols=edge).occ_symbol == near.occ_symbol
    over = {EXPIRY: _vol(EXPIRY, 0.1251, realised=0.25), LATER: edge[LATER]}
    assert _pick(book, _cfg(**{KEY: 0.125}), vols=over).occ_symbol == far.occ_symbol
    assert which(0.12, 0.13) == near.occ_symbol
    assert which(0.12, 0.09) == far.occ_symbol
    assert which(0.12, 0.05) == far.occ_symbol
    # a RICH expiry with every other expiry rich too: bought through at the wide band, nothing
    # at the shared one (the 14 Oct case, 353 of 353 cycles)
    vols = {EXPIRY: _vol(EXPIRY, 0.078), LATER: _vol(LATER, 0.20)}
    assert _pick(book, _cfg(), vols=vols) is None
    assert _pick(book, _cfg(**{KEY: 0.09}), vols=vols).occ_symbol == near.occ_symbol


@pytest.mark.parametrize("door", ["environment", "venue-credentials", "settings-row",
                                  "enforce-profile", "hand-built-config", "boot"])
def test_a_prod_profile_ran_the_widened_rich_band(door, tmp_path):
    """Prod keeps the shared 0.05 line whatever a row or a line says, at every door: the
    environment, a real-money venue's credentials (which force prod whatever TBOT_PROFILE
    says), a settings row applied after the environment, ``enforce_profile`` on a paper
    configuration, a hand-built configuration that carries ``profile: prod``, and the boot."""
    if door == "environment":
        cfg = load_config(env={**PROD, "TBOT_OPENING_DRIVE_RICH_PREMIUM_MAX": "0.13"})
    elif door == "venue-credentials":
        cfg = load_config(env={"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set",
                               "TBOT_OPENING_DRIVE_RICH_PREMIUM_MAX": "0.13"})
        assert cfg["profile"] == "prod"
    elif door == "settings-row":
        cfg = apply_overlay(load_config(env=dict(PROD)), {KEY: 0.13}, env=dict(PROD))
    elif door == "enforce-profile":
        cfg = enforce_profile({**load_config(env={}), KEY: 0.13}, dict(PROD))
    elif door == "hand-built-config":
        cfg = {**load_config(env={}), "profile": "prod", KEY: 0.13}
        assert drive_rich_band(cfg) == FAIR_BAND, "the reader trusted a prod config's value"
    else:
        (tmp_path / "config_cache.json").write_text(json.dumps({KEY: 0.13}))
        booted = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **PROD,
                        "TBOT_OPENING_DRIVE_RICH_PREMIUM_MAX": "0.13"})
        try:
            cfg = dict(booted.config)
        finally:
            booted.close()
    assert cfg[KEY] == RICH_BAND_PROD == 0.05 or door == "hand-built-config"
    assert drive_rich_band(cfg) == FAIR_BAND
    # and the decision, not just the number: a +8.3 expiry is skipped on that host
    near = _call(402.0, 0.30)
    far = _call(402.0, 0.30, expiry=LATER)
    vols = {EXPIRY: _vol(EXPIRY, 0.083), LATER: _vol(LATER, 0.0)}
    got = _pick(_book(near, far), cfg, vols=vols)
    assert got is not None and got.occ_symbol == far.occ_symbol


def test_the_paper_account_kept_the_band_it_was_given():
    """The counter-case: the clamp is prod's. Paper obeys a row and a line inside the bounds, and
    the shipped default is the old behaviour."""
    paper = load_config(env={})
    assert paper[KEY] == 0.05 and paper["profile"] == "paper"
    assert apply_overlay(paper, {KEY: 0.09}, env={})[KEY] == 0.09
    assert load_config(env={"TBOT_OPENING_DRIVE_RICH_PREMIUM_MAX": "0.13"})[KEY] == 0.13
    assert drive_rich_band(_cfg(**{KEY: 0.13})) == 0.13
    # a prod ceiling is a `min`: lower is the safe side, and 0.05 is the bound's own floor
    assert PROD_CEILINGS[KEY] == RICH_BAND_PROD == RICH_BAND_RANGES[KEY][0]


def test_the_shared_fair_band_moved_with_the_drive_dial():
    """Only the drive reads the dial. The shared line the desk, the scoring and R10 read stays
    +5 whatever the drive's band is: ``FAIR_BAND`` is a constant, a +8.3 reading is still RICH
    to every other reader, and its buyer multiplier is still the rich penalty. Nothing outside
    the drive, the reading and the configuration names the key."""
    cfg = _cfg(**{KEY: 0.13})
    assert drive_rich_band(cfg) == 0.13
    assert volatility.FAIR_BAND == FAIR_BAND == 0.05
    reading = _vol(EXPIRY, 0.083)
    assert reading.richness is Richness.RICH
    assert reading.buyer_factor < 1.0
    # a reading at +4 stays FAIR under both bands (the dial can only relax the SKIP)
    assert _vol(EXPIRY, 0.04).richness is Richness.FAIR

    readers = []
    for path in SRC.rglob("*.py"):
        text = path.read_text()
        if "opening_drive_rich_premium_max" in text or "RICH_BAND_KEY" in text:
            readers.append(path.relative_to(SRC).as_posix())
    allowed = {"config.py", "compute/drive_next_best.py", "compute/opening_drive.py",
               "risk/cost_gate.py", "storage/config_table.py", "app.py", "web/api.py",
               "web/static/index.html"}
    assert set(readers) <= allowed, sorted(set(readers) - allowed)
    for forbidden in ("compute/volatility.py", "compute/signal_desk.py", "compute/decision.py",
                      "risk/rules.py", "compute/marketview.py"):
        assert forbidden not in readers, forbidden


def test_a_rich_skip_reason_printed_the_wrong_band():
    """The refusal sentence names the expiry, its premium and the band THE DRIVE APPLIED. It
    printed the shared +5 beside a drive that was applying +9 -- a number that argues with the
    decision. At the default the sentence is the same shape with +5."""
    only = _call(402.0, 0.30)
    book = _book(only)
    reading = _read("up")
    vols = {EXPIRY: _vol(EXPIRY, 0.12)}

    for band, text in ((0.05, "the band is +5"), (0.09, "the band is +9"),
                       (0.07, "the band is +7")):
        cfg = _cfg(**{KEY: band})
        funnel = drive_funnel(book, reading, asof=DAY, config=cfg, vols=vols)
        assert funnel is not None and funnel.first_zero == "rich"
        sentence = funnel.sentence()
        assert f"{EXPIRY:%d %b} is +12.0 pts over realised, {text}" in sentence, sentence
        assert "least rich +" not in sentence, sentence
        stage = next(s for s in funnel.stages if s.stage == "rich")
        assert stage.detail == f"{EXPIRY:%d %b} is +12.0 pts over realised, {text}"

    # through the proposer's own sentence builder, not only the funnel
    cfg = _cfg(**{KEY: 0.09})
    funnel = drive_funnel(book, reading, asof=DAY, config=cfg, vols=vols)
    line = _no_contract_reason(reading, book, priced=[], offer=lambda q: None, budget=250.0,
                               config=cfg, funnel=funnel)
    assert "the band is +9" in line and "the band is +5" not in line, line


def test_the_rich_band_row_and_line_were_unbounded():
    """One declaration, two doors, each refusing what no reading can be given: below the shared
    line (nothing is richer than "rich"), above 25 points, NaN, a sign typo -- by a TBOT line (the
    shipped default stands, said at ERROR) and by a settings row (refused with a complaint). The
    ends and the values the funnel note named are inside."""
    assert ENV_RANGES[KEY] == BOUNDS[KEY] == RICH_BAND_RANGES[KEY] == (0.05, 0.25)
    assert DEFAULTS[KEY] == RICH_BAND_RANGES[KEY][0]
    # the reader names the key by its literal (the scan in tests/test_config.py looks for the
    # string), so the constant the doors use must be that same spelling
    assert KEY == "opening_drive_rich_premium_max"
    for value in (0.049, 0.0, -0.1, 0.2501, 0.30, 1.0, 9.0, float("nan"), float("inf")):
        accepted, complaints = validate_overlay({KEY: value}, dict(DEFAULTS))
        assert KEY not in accepted and complaints and KEY in complaints[0], value
        cfg = load_config(env={"TBOT_OPENING_DRIVE_RICH_PREMIUM_MAX": str(value)})
        assert cfg[KEY] == DEFAULTS[KEY], value
    for value in (0.05, 0.07, 0.09, 0.13, 0.25):
        accepted, complaints = validate_overlay({KEY: value}, dict(DEFAULTS))
        assert accepted == {KEY: value} and not complaints, value
        assert load_config(env={"TBOT_OPENING_DRIVE_RICH_PREMIUM_MAX": str(value)})[KEY] == value


def test_a_hand_built_configuration_with_an_unusable_band_loosened_the_skip(caplog):
    """The last guard, in the one reader: out of range, not a number or a bool is the shared
    line (the tighter, and the behaviour that preceded the key), said at ERROR once; it never
    reaches a comparison against NaN, which would pass every expiry."""
    for bad in (0.01, 0.0, -1.0, 0.26, 5.0, float("nan"), float("inf"), "0.09", True, [0.09]):
        with caplog.at_level(logging.ERROR, logger="tbot.compute.drive_next_best"):
            assert drive_rich_band({KEY: bad}) == FAIR_BAND, bad
    near = _call(402.0, 0.30)
    far = _call(402.0, 0.30, expiry=LATER)
    vols = {EXPIRY: _vol(EXPIRY, 0.083), LATER: _vol(LATER, 0.0)}
    for bad in (float("nan"), 0.26, "0.09"):
        got = _pick(_book(near, far), _cfg(**{KEY: bad}), vols=vols)
        assert got is not None and got.occ_symbol == far.occ_symbol, bad
    assert drive_rich_band({KEY: 0.25}) == 0.25 and drive_rich_band({}) == FAIR_BAND
    assert drive_rich_band(None) == FAIR_BAND


# ============================================================ boot line, page and rollback
def _band_line(records) -> str:
    lines = [r.getMessage() for r in records
             if r.getMessage().startswith("opening drive rich-expiry band:")]
    assert len(lines) == 1, [r.getMessage() for r in records if "rich" in r.getMessage()]
    return lines[0]


def test_the_boot_said_nothing_about_buying_through_a_rich_expiry():
    """A refusal is silent and a widened band changes which contracts the drive buys, so the boot
    logs the value and its SOURCE, and above the shared line says PLAINLY that the drive will buy
    an expiry the surface calls rich, with one worked example and no promise."""
    default = _band_line(_boot())
    assert "skips an expiry priced more than +5 points" in default, default
    assert f"{KEY}=0.05 [default]" in default, default
    assert "WILL BUY" not in default

    rows = _boot(rows={KEY: 0.09})
    wide = _band_line(rows)
    assert "WILL BUY an expiry the volatility surface calls rich" in wide, wide
    assert "up to +9 points" in wide and "+5" in wide, wide
    assert f"{KEY}=0.09 [settings row (the built-in default is 0.05)]" in wide, wide
    assert "not a forecast of profit or loss" in wide, wide
    # one example, with the arithmetic that can be checked
    model, lower = example_reprice(0.09)
    assert f"${model:.2f} a share in Black-Scholes" in wide, wide
    assert f"${lower:.2f}" in wide and f"${(model - lower) * 100:.0f} a contract" in wide, wide
    assert [r for r in rows if r.levelno == logging.WARNING
            and r.getMessage().startswith("opening drive rich-expiry band:")], (
        "a widened band is a WARNING, so it is read")

    env = _band_line(_boot(env={"TBOT_OPENING_DRIVE_RICH_PREMIUM_MAX": "0.13"}))
    assert "up to +13 points" in env and f"{KEY}=0.13 [environment]" in env, env

    prod = _band_line(_boot(env=dict(PROD), rows={KEY: 0.13}))
    assert "skips an expiry priced more than +5 points" in prod, prod
    assert "pinned at +5 points by the prod profile" in prod, prod
    assert "WILL BUY" not in prod


def test_the_boot_example_was_not_the_worked_arithmetic():
    """The example in the line is Black-Scholes on the funnel note's own numbers, recomputed here
    with an independent normal CDF, and is not a recorded vega or a measured edge."""
    def cdf(x):
        # Abramowitz and Stegun 26.2.17, an implementation independent of math.erf
        t = 1.0 / (1.0 + 0.2316419 * abs(x))
        poly = t * (0.319381530 + t * (-0.356563782 + t * (1.781477937 + t * (
            -1.821255978 + t * 1.330274429))))
        w = 1.0 - math.exp(-x * x / 2.0) / math.sqrt(2 * math.pi) * poly
        return w if x >= 0 else 1.0 - w

    def call(sigma):
        t = EXAMPLE_CALENDAR_DAYS / 365.0
        d1 = (math.log(EXAMPLE_SPOT / EXAMPLE_STRIKE) + 0.5 * sigma * sigma * t) / (
            sigma * math.sqrt(t))
        return EXAMPLE_SPOT * cdf(d1) - EXAMPLE_STRIKE * cdf(d1 - sigma * math.sqrt(t))

    for points in (0.05, 0.09, 0.13):
        model, lower = example_reprice(points)
        assert model == pytest.approx(call(EXAMPLE_IMPLIED), abs=2e-4)
        assert lower == pytest.approx(call(EXAMPLE_IMPLIED - points / EXAMPLE_CLOCK), abs=2e-4)
    assert (EXAMPLE_SPOT, EXAMPLE_STRIKE, EXAMPLE_ASK) == (375.23, 390.0, 1.16)
    assert 0.0 < example_reprice(0.09)[1] < example_reprice(0.09)[0] < 2.0


def test_the_cost_gate_reading_and_the_switches_page_said_two_bands(tmp_path):
    """One function serves the boot line and ``/api/switches``: the same band, the same source,
    and the page draws it (the repository's rule: a served field with no reader in the page is
    not a feature)."""
    cfg = {**load_config({}), "data_dir": str(tmp_path)}
    body = api_mod._switches_payload(DashboardState(config=cfg), NOW)
    rb = body["cost_gate"]["rich_band"]
    assert rb["band_points"] == pytest.approx(5.0) and rb["widened"] is False
    assert rb["sources"][KEY] == "default" and rb["problem"] is None
    assert rb == cost_gate_reading(cfg, None)["rich_band"] | {"sources": rb["sources"]}

    out = run_page(f"""
      renderSwitches({js(body)});
      __out={{html:__els['costgate'].innerHTML, cls:__els['costgate'].className}};
    """, tmp_path=tmp_path)
    assert "Drive rich-expiry band:" in out["html"] and "+5 points" in out["html"], out
    assert f"{KEY} = 0.05 (default)" in out["html"], out["html"]

    wide_cfg = {**load_config({}), KEY: 0.13, "data_dir": str(tmp_path)}
    wide = api_mod._switches_payload(DashboardState(config=wide_cfg), NOW)["cost_gate"]["rich_band"]
    assert wide["widened"] is True and wide["band_points"] == pytest.approx(13.0)
    assert wide["example"]["strike"] == 390.0 and "WILL BUY" in wide["text"]

    prod_cfg = load_config(dict(PROD)) | {"data_dir": str(tmp_path)}
    prod = api_mod._switches_payload(DashboardState(config=prod_cfg), NOW)["cost_gate"]["rich_band"]
    assert prod["band_points"] == pytest.approx(5.0) and prod["widened"] is False
    assert "pinned at +5 points by the prod profile" in prod["sources"][KEY]

    # a value the drive REFUSES to read is a sentence in the reading, not a silent +5
    bad = {**load_config(env={}), KEY: 99.0}
    reading = cost_gate_reading(bad, {KEY: "settings row"})["rich_band"]
    assert reading["band_points"] == pytest.approx(5.0)
    assert reading["problem"] and "99" in reading["problem"] and "settings row" in reading["problem"]


def test_the_rich_band_row_was_not_the_rollback_the_sync_tool_deleted(capsys):
    """The built-in default (0.05) IS the old behaviour, so unlike the keys whose default is the
    decision the way back is to CLEAR the row (or set 0.05). The sync tool must therefore name a
    row of 0.09 as drift to clear by name, and must not call it a standing rollback to keep."""
    config = load_config(env={})
    rows = {KEY: 0.09}
    assert standing_rollback_rows(config, rows) == frozenset()
    lines = config_sync.describe(config_sync.drift(config, rows))
    assert lines and remedy_for(KEY) in lines[0], lines
    # a row at the default is not drift at all
    assert not config_sync.describe(config_sync.drift(config, {KEY: 0.05}))


def test_the_entry_arms_registry_cannot_see_the_rich_band():
    """The entry-arms shadow passes no volatility surface to ``select_contract`` (the registry
    says "not replayed"), so its picks cannot depend on the band and the key is deliberately NOT
    in its registry hash: adding it would split every pooled sample for a number that moves no
    shadow pick. If the shadow ever replays the surface, the line below must change and the key
    must join the registry."""
    from tbot.research import entry_arms as ea

    assert ea.RICH_SURFACE_FILTER == "not replayed" or KEY in ea.SELECTION_CONFIG_KEYS
    from tests.test_entry_arms import CFG
    assert ea.registry_hash(dict(CFG, **{KEY: 0.13})) == ea.registry_hash(dict(CFG))


def test_every_stage_the_funnel_counts_has_its_own_words():
    """A stage the funnel counts with no label raised ``KeyError`` inside a refusal sentence.
    ``held`` joined ``STAGES``; every table that is keyed by stage names it."""
    from tbot.compute import opening_drive as od

    assert STAGES[-1] == "held"
    for table in (od._STAGE_LABEL, od._STAGE_SHORT, od._ALONE_NAME):
        assert "held" in table, sorted(table)
