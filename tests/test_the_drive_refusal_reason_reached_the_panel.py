"""The drive fired, bought nothing, and the panel said the wrong thing or nothing.

On Monday at 09:31 the operator will open the refusals panel and the log to see
why the opening drive did or did not trade. Two paths told them the wrong thing,
and one told them nothing (Opus review of DRIVE-EARLY-FOLLOW, K2 and K7b):

* **K2.** When the drive fired but the BOOK was refused (captured before the
  official open: a pre-bell or stale capture), `select_contract` logged the true
  reason at INFO -- "captured at 09:16:49 ET, before the official open" -- and
  its caller then appended to `result.errors`, which is what `/api/refusals`
  files, "no contract in the nearest expiries is inside the lab budget, the
  delta band, the liquidity gate and a tenor the surface does not call rich".
  A pre-bell book read as a budget problem that did not exist. The caller also
  called `select_contract` a second time to diagnose, so the refusal line was
  logged twice a cycle.
* **K7b.** When `quote.round_trip_friction()` returned `None` the proposer
  returned `[]` with no reason at all. Unknown is not zero, and a silent empty
  list is indistinguishable from a considered decision. The sizing refusal
  (`qty <= 0`) two lines below it was silent in the same way.

The counter-case is half of this file: a budget refusal must still read as a
budget refusal, and "nothing is in the band" must still read as that. The reason
is replaced only where the generic sentence was false.

Nothing about WHICH orders are placed may change. The tests that pin that are
the existing ones (`test_the_drive_chose_under_its_budget_and_offered_over_it`);
`test_a_refusal_diagnosis_changed_which_contract_it_named` pins that the single
call's bookkeeping names the same contract the second call used to.
"""

from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

import tbot.app as app_module
from tbot.app import _make_proposer, build
from tbot.compute.freshmark import Mark
from tbot.compute.marketview import MarketView
from tbot.data.bars import Bar, BarSeries
from tbot.data.chain import OptionQuote
from tbot.engine import CycleResult
from tbot.market_calendar import ET, session_for
from tbot.ops.health import Level
from tbot.risk.portfolio import Portfolio
from tbot.shadow_learning.compute.opening_drive import STRATEGY as OPENING_DRIVE
from tbot.shadow_learning.compute.opening_drive import select_contract
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401
from tests.legacy_cost_gate import LEGACY_COST_GATE
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON
from tests.legacy_friday import LEGACY_FRIDAY

# The first cycle at which the early drive can price: Thursday 3 Sep 2026,
# 09:31:49 ET, a book ingested at that second.
AT = dt.datetime(2026, 9, 3, 9, 31, 49, tzinfo=ET)
CHOSEN = "TSLA260909C00410000"           # what the Cboe fixture picks at $1,000

GENERIC = "no contract in the nearest expiries"


@pytest.fixture()
def app(tmp_path):
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    # The half-share geometry the budget refusals below were measured on (a
    # $125 budget on the $1,000 float); the shipped share is 1.0, at which the
    # fixture's $140 shifted limit is inside the budget and nothing is refused.
    a.config["opening_drive_budget_share"] = 0.5
    # The pick every test here was measured on (CHOSEN) is a $5-friction contract on a
    # recorded Cboe chain. The shipped cost gate (multiple 4, $12 tier) refuses it before the
    # ranking now, which is the QUICK-PROFIT-2 behaviour and has its own tests
    # (tests/test_quick_profit_fix_cost_gate_before_rank.py); this file's subject is the
    # WORDING of a drive refusal, so it judges the same chain at the gate it was measured at.
    a.config.update(LEGACY_COST_GATE)
    # And at the two-hour entry decay horizon CHOSEN was measured under (the shipped one became
    # the ladder's one hour on 13 Oct 2026, a 130% a day ceiling, which takes a faster contract
    # from the same chain). This file's subject is the WORDING of a refusal, not the ceiling.
    a.config.update(LEGACY_ENTRY_HORIZON)
    # And at the $250 cap the budget refusals were measured under (FRIDAY-MODE, 19 Oct 2026).
    a.config.update(LEGACY_FRIDAY)
    yield a
    a.close()


def _propose(app, snapshot, *, at=AT, ingest=None, level=Level.L4_FULL):
    """Run the real proposer on a +0.50% open; return (drive intents, errors).

    ``ingest`` defaults to ``at``: a book fetched this very second, which for the
    Cboe fixture (no publisher stamp, so the 900-second floor applies) was
    captured at 09:16:49 -- before the 09:30 bell.
    """
    session = session_for(at.date())
    assert session is not None
    bars = [Bar(ts=session.open, open=400.0, high=402.0, low=400.0,
                close=402.0, volume=500_000)]
    app.dashboard.intraday = BarSeries("TSLA", "5m", bars)
    app.dashboard.regime = None
    snap = dataclasses.replace(
        snapshot, ingest_ts=(ingest or at).astimezone(dt.UTC))
    propose = _make_proposer(app.config, app.dashboard,
                             app.dashboard.opening_drive_log)
    result = CycleResult(at=at, level=level, market_open=True)
    out = [i for i in propose(snap, [], result)
           if (i.meta or {}).get("strategy") == OPENING_DRIVE]
    assert len(out) <= 1
    return out, result.errors


def _drive_lines(errors):
    return [e for e in errors if e.startswith("opening drive")]


def _shifted_to(value):
    """A `MarketView.mark` that carries every contract's mark to ``value``."""
    real_mark = MarketView.mark

    def shifted(self, occ_symbol):
        m = real_mark(self, occ_symbol)
        if m is None:
            return None
        return Mark(value=value, basis="shifted", effective_age_s=0.0,
                    shift=value - m.recorded, recorded=m.recorded)
    return shifted


def _count_selections(monkeypatch):
    """Wrap the app's `select_contract` and return the list its calls land in."""
    calls: list[int] = []

    def counting(*a, **k):
        calls.append(1)
        return select_contract(*a, **k)
    monkeypatch.setattr(app_module, "select_contract", counting)
    return calls


@pytest.fixture()
def fires(app, snapshot):
    """Guard against a vacuous file: the drive really fires on this clock."""
    intents, errors = _propose(app, snapshot, ingest=AT + dt.timedelta(minutes=15))
    assert intents, ("the fixture drive does not trade at 09:31:49 on a book "
                     f"captured after the bell, so every test here would pass "
                     f"for the wrong reason: {errors}")
    app.dashboard.opening_drive_log.days.clear()
    return True


# --------------------------------------------------------------------- K2 ----

def test_a_pre_bell_book_refusal_was_filed_as_a_budget_problem(
        app, snapshot, fires):
    """The cycle's refusal must name the capture time and the official open.

    Mutation: restore the generic sentence for every empty selection, and this
    fails -- the panel then names a budget, a delta band and a liquidity gate
    for a book that was never eligible.
    """
    intents, errors = _propose(app, snapshot)      # captured 09:16:49

    assert intents == []
    lines = _drive_lines(errors)
    assert len(lines) == 1, lines
    line = lines[0]
    assert "09:16:49" in line, line
    assert "before the official open at 09:30" in line, line
    # The age the guard judged the book at (ingest less capture), not the age
    # the book declares: a Cboe-shaped book is held to the 900-second floor.
    assert "ingested 09:31:49 ET, 900s after the capture" in line, line
    assert "bar" in line and "+0.50%" in line, line     # the drive's own reading
    assert GENERIC not in line, line
    assert "lab budget" not in line and "delta band" not in line, line


def test_a_pre_bell_book_refusal_carries_the_same_sentence_the_log_carries(
        app, snapshot, fires, caplog):
    """The panel and the INFO log say one thing, so a reader of either is told
    the same cause. The log line is `select_contract`'s own."""
    with caplog.at_level("INFO", logger="tbot.compute.contract_selection"):
        _, errors = _propose(app, snapshot)

    logged = [r.getMessage() for r in caplog.records
              if "no contract selected" in r.getMessage()]
    assert len(logged) == 1, ("the refusal was logged " f"{len(logged)} times a "
                              "cycle; the diagnosis called select_contract again")
    cause = logged[0].split("no contract selected, ", 1)[1]
    assert cause in _drive_lines(errors)[0], (cause, errors)


def test_a_budget_refusal_still_reads_as_a_budget_refusal(
        app, snapshot, fires, monkeypatch):
    """Counter-case: where the generic or budget text was TRUE it stays.

    Two shapes. A shifted mark that carries the offered limit over the $125
    budget names the contract and the budget; a $400 float leaves nothing in
    the band under $100 and says so in the original words. Neither mentions a
    capture time -- the book here is today's.

    Each shape is also reached by ONE selection. The wording alone is the same
    before and after this change, so it cannot show the new path is the one
    running; the selection count can: the old caller selected a second time to
    learn which contract the budget refused.

    Mutation: reinstate the second diagnostic `select_contract` call, and both
    count assertions fail.
    """
    calls = _count_selections(monkeypatch)
    fresh = AT + dt.timedelta(minutes=15)     # captured 09:31:49: after the bell

    with monkeypatch.context() as mp:
        mp.setattr(MarketView, "mark", _shifted_to(1.40))
        intents, errors = _propose(app, snapshot, ingest=fresh)
    assert intents == []
    over = _drive_lines(errors)
    assert len(over) == 1, over
    assert CHOSEN in over[0] and "is over the drive's" in over[0], over
    assert "budget" in over[0] and "captured at" not in over[0], over
    assert len(calls) == 1, f"over budget: {len(calls)} selections"

    app.dashboard.opening_drive_log.days.clear()
    app.dashboard.portfolio = Portfolio(starting_cash=400.0)
    calls.clear()
    intents, errors = _propose(app, snapshot, ingest=fresh)
    assert intents == []
    band = _drive_lines(errors)
    assert len(band) == 1, band
    # The generic sentence is gone from this path (13 Oct 2026: it named four rules and
    # omitted the fifth that bound): the funnel names the stage that emptied the book, and
    # on a $400 float that is the lab budget.
    assert "0 left after the lab budget" in band[0], band
    assert GENERIC not in band[0], band
    assert "captured at" not in band[0], band
    assert len(calls) == 1, f"nothing in the band: {len(calls)} selections"


def test_the_drive_diagnosed_a_refusal_by_calling_select_contract_twice(
        app, snapshot, fires, monkeypatch):
    """Count the calls. One selection per cycle, whatever the cause of the
    refusal -- the second, diagnostic call logged the stale-book line twice and
    re-ran the whole selection to learn something the first call knew."""
    calls = []

    def counting(*a, **k):
        calls.append(1)
        return select_contract(*a, **k)
    monkeypatch.setattr(app_module, "select_contract", counting)
    real_mark = MarketView.mark

    def shifted(self, occ_symbol):
        m = real_mark(self, occ_symbol)
        if m is None:
            return None
        return Mark(value=1.40, basis="shifted", effective_age_s=0.0,
                    shift=1.40 - m.recorded, recorded=m.recorded)
    fresh = AT + dt.timedelta(minutes=15)

    calls.clear()
    _propose(app, snapshot)
    assert len(calls) == 1, f"stale book: {len(calls)} selections"

    app.dashboard.opening_drive_log.days.clear()
    calls.clear()
    with monkeypatch.context() as mp:
        mp.setattr(MarketView, "mark", shifted)
        _propose(app, snapshot, ingest=fresh)
    assert len(calls) == 1, f"over budget: {len(calls)} selections"

    app.dashboard.opening_drive_log.days.clear()
    app.dashboard.portfolio = Portfolio(starting_cash=400.0)
    calls.clear()
    _propose(app, snapshot, ingest=fresh)
    assert len(calls) == 1, f"nothing in the band: {len(calls)} selections"


def test_a_refusal_diagnosis_changed_which_contract_it_named(
        app, snapshot, fires, monkeypatch):
    """The budget sentence names the contract `select_contract` WOULD have
    ranked first had the offered price not refused it -- what the removed second
    call (no `offered`, no `budget`) returned. Compared for each of several
    shifted marks, so a drift in the ranking copied into the app shows up here
    rather than as a different contract named on Monday.

    This is the end-to-end half: it runs the real proposer, so what is under
    test is that the contracts `select_contract` priced actually reach the
    diagnosis (the `priced` list `_offered` fills). Mutations: stop recording
    in `_offered` and no line names a contract, so the final assertion fails;
    reinstate the second `select_contract` call and the selection count does.
    The ranking itself is pinned, book by book, by the parametrized test below.
    """
    calls = _count_selections(monkeypatch)
    real_mark = MarketView.mark
    fresh = AT + dt.timedelta(minutes=15)
    book = dataclasses.replace(snapshot, ingest_ts=fresh.astimezone(dt.UTC))
    expected = None
    for value in (1.30, 1.40, 1.60):
        def shifted(self, occ_symbol, value=value):
            m = real_mark(self, occ_symbol)
            if m is None:
                return None
            return Mark(value=value, basis="shifted", effective_age_s=0.0,
                        shift=value - m.recorded, recorded=m.recorded)
        app.dashboard.opening_drive_log.days.clear()
        calls.clear()
        with monkeypatch.context() as mp:
            mp.setattr(MarketView, "mark", shifted)
            intents, errors = _propose(app, snapshot, ingest=fresh)
        assert len(calls) == 1, f"mark {value}: {len(calls)} selections"
        if intents:
            continue
        named = [e for e in _drive_lines(errors)
                 if "with no other contract in the band" in e]
        if not named:
            continue          # refused later (e.g. above fair value), not here
        assert len(named) == 1, errors
        if expected is None:
            from tbot.shadow_learning.compute.opening_drive import (
                drive_budget,
                read_drive,
            )
            reading = read_drive(now=AT, series=app.dashboard.intraday,
                                 config=app.config,
                                 drive_log=app.dashboard.opening_drive_log,
                                 venue_is_remote=None)
            budget = drive_budget(app.config)
            pick = select_contract(book, reading, asof=AT.date(),
                                   config=app.config, budget=budget)
            expected = pick.occ_symbol if pick else None
        assert expected is None or expected in named[0], (expected, named)
    assert expected is not None, "no shifted mark produced a budget refusal"


# --------------------------------------------------------------------- K7b ---

def test_an_unknown_friction_returned_no_order_with_no_reason(
        app, snapshot, fires, monkeypatch):
    """`round_trip_friction()` is None when the spread is unknown. The proposer
    returned [] and appended nothing: a parser or feed bug and a considered
    decision looked identical. The reason must say the friction is unknown."""
    monkeypatch.setattr(OptionQuote, "round_trip_friction",
                        lambda self, crossing=1.0: None)
    fresh = AT + dt.timedelta(minutes=15)

    intents, errors = _propose(app, snapshot, ingest=fresh)

    assert intents == []
    lines = _drive_lines(errors)
    assert len(lines) == 1, errors
    assert "friction" in lines[0] and "unknown" in lines[0], lines
    assert CHOSEN in lines[0], lines


def test_a_level_that_sizes_the_drive_to_nothing_returned_no_order_in_silence(
        app, snapshot, fires, monkeypatch):
    """The sizing refusal below the friction one was silent in the same way."""
    monkeypatch.setattr(app_module, "_sized_for_level", lambda q, level: 0)
    fresh = AT + dt.timedelta(minutes=15)

    intents, errors = _propose(app, snapshot, ingest=fresh)

    assert intents == []
    lines = _drive_lines(errors)
    assert len(lines) == 1, errors
    assert CHOSEN in lines[0] and "size" in lines[0], lines


def _cause_stale_book(app, mp):
    return AT                                   # captured 09:16:49


def _cause_over_budget(app, mp):
    mp.setattr(MarketView, "mark", _shifted_to(1.40))
    return AT + dt.timedelta(minutes=15)


def _cause_nothing_in_the_band(app, mp):
    app.dashboard.portfolio = Portfolio(starting_cash=400.0)
    return AT + dt.timedelta(minutes=15)


def _cause_unknown_friction(app, mp):
    mp.setattr(OptionQuote, "round_trip_friction",
               lambda self, crossing=1.0: None)
    return AT + dt.timedelta(minutes=15)


def _cause_sized_to_nothing(app, mp):
    mp.setattr(app_module, "_sized_for_level", lambda q, level: 0)
    return AT + dt.timedelta(minutes=15)


# cause -> (setup, what the one line must say, what it must NOT say)
CAUSES = {
    "a pre-bell book": (_cause_stale_book, "before the official open", GENERIC),
    "an offered price over the budget": (
        _cause_over_budget, "is over the drive's", GENERIC),
    # (the funnel's sentence, not the generic one: see
    # tests/test_the_no_contract_reason_named_the_rule_that_bound.py)
    "nothing in the band": (_cause_nothing_in_the_band,
                            "0 left after the lab budget", "captured at"),
    "an unknown friction": (_cause_unknown_friction, "friction", GENERIC),
    "a level that sizes it to nothing": (
        _cause_sized_to_nothing, "sizes", GENERIC),
}


@pytest.mark.parametrize("cause", list(CAUSES))
def test_a_fired_drive_that_bought_nothing_said_the_wrong_cause_or_none(
        app, snapshot, fires, monkeypatch, cause):
    """Every way a fired drive can end without an order, each told apart: one
    line, from one selection, saying THAT cause and not another's.

    A count of lines alone would have passed before this change for the pre-bell
    and the budget causes (the old caller also wrote one generic line); what it
    could not tell was WHICH. So each row names the words its line must carry
    and the words it must not. Mutations: restore the generic sentence for an
    empty selection (the pre-bell row fails); delete the friction or the sizing
    refusal's append (those rows find no line); select twice (every row's
    selection count).
    """
    setup, must_say, must_not = CAUSES[cause]
    calls = _count_selections(monkeypatch)
    with monkeypatch.context() as mp:
        ingest = setup(app, mp)
        intents, errors = _propose(app, snapshot, ingest=ingest)

    assert intents == []
    lines = _drive_lines(errors)
    assert len(lines) == 1, (cause, errors)
    assert must_say in lines[0], (cause, lines)
    assert must_not not in lines[0], (cause, lines)
    assert len(calls) == 1, f"{cause}: {len(calls)} selections"


def test_the_traded_path_is_untouched_and_appends_no_refusal(
        app, snapshot, fires, monkeypatch):
    """Requirement zero. The order that was placed before is placed now, with
    the same contract, quantity and limit, and NO line on the refusals panel --
    not one of the new refusals, and not a stale diagnosis left over from
    building them.

    It cannot fail on the old code (nothing changed for a trade), and is not
    meant to; it fails on the mistake of reasoning about a refusal before
    knowing there is one. Mutation: build the reason ahead of the
    `quote is None` check, and a trade carries a refusal line -- this fails.
    One selection, too: a trade never pays for a diagnostic one.
    """
    calls = _count_selections(monkeypatch)
    fresh = AT + dt.timedelta(minutes=15)
    intents, errors = _propose(app, snapshot, ingest=fresh)

    assert len(intents) == 1, errors
    intent = intents[0]
    assert intent.legs[0].quote.occ_symbol == CHOSEN
    assert intent.quantity == 1
    assert intent.limit_price == pytest.approx(1.09)
    assert _drive_lines(errors) == [], errors
    assert len(calls) == 1, f"a trade took {len(calls)} selections"


# ------------------------------------------------------------ never raises ---

def test_the_refusal_diagnosis_raised_and_took_the_proposer_with_it(
        app, snapshot, fires, monkeypatch):
    """The reason is bookkeeping and must never cost the cycle. If the book
    check or the repricing used to name the contract raises, the proposer still
    returns and the line says the cause could not be determined."""
    def boom(*a, **k):
        raise RuntimeError("book check blew up")
    monkeypatch.setattr(app_module, "book_refusal", boom)

    intents, errors = _propose(app, snapshot)          # pre-bell: refused

    assert intents == []
    lines = _drive_lines(errors)
    assert len(lines) == 1, errors
    assert "could not be determined" in lines[0], lines


# ------------------------------------- the diagnosis, unit by unit ----------

def _books():
    """Hand-built books with several candidates, to rank. Every quote is
    inside the delta band and the $125 budget by its recorded ask."""
    from tests.test_opening_drive import DAY, _quote, _snapshot
    near, far = DAY + dt.timedelta(days=2), DAY + dt.timedelta(days=5)
    low = _quote(412.0, "C", near, bid=0.68, ask=0.70, delta=0.20)
    high = _quote(404.0, "C", near, bid=1.08, ask=1.10, delta=0.45)
    tied_a = _quote(406.0, "C", near, bid=0.88, ask=0.90, delta=0.45)
    later = _quote(404.0, "C", far, bid=1.08, ask=1.10, delta=0.60)
    return {
        "one expiry, two deltas": _snapshot([low, high]),
        "the nearer expiry wins over a higher delta further out":
            _snapshot([low, later, high]),
        "a delta tie is broken on the symbol": _snapshot([tied_a, high, low]),
    }


@pytest.mark.parametrize("name", list(_books()))
def test_a_refusal_diagnosis_changed_which_contract_it_named_over_many_books(
        name):
    """The contract named for a budget refusal is the one the REMOVED second
    `select_contract` call (no `offered`) returned. The ranking is copied into
    the app, so this fails the build when the two drift apart."""
    from types import SimpleNamespace

    from tbot.config import load_config
    from tbot.shadow_learning.compute.opening_drive import drive_budget
    from tests.test_opening_drive import DAY, _reading

    config = load_config({})
    book = _books()[name]
    reading = _reading()
    priced: list = []

    def refuse(q):
        priced.append(q)
        return 9.99                       # over any budget

    budget = drive_budget(config)
    assert select_contract(book, reading, asof=DAY, config=config,
                           budget=budget, offered=refuse) is None
    assert priced, "the books here must reach the offered price"
    old_second_call = select_contract(book, reading, asof=DAY, config=config)
    assert old_second_call is not None

    line = app_module._no_contract_reason(
        reading, book, priced=priced, budget=budget,
        offer=lambda q: SimpleNamespace(basis="recorded", price=9.99))

    assert old_second_call.occ_symbol in line, (name, line)
    assert "is over the drive's" in line and "budget" in line, line
    assert "captured at" not in line, line


def test_a_diagnosis_with_nothing_priced_says_nothing_was_in_the_band():
    from tests.test_opening_drive import _reading, _snapshot

    line = app_module._no_contract_reason(
        _reading(), _snapshot([]), priced=[], offer=lambda q: None,
        budget=125.0)

    assert GENERIC in line and "lab budget" in line, line


def test_a_diagnosis_whose_pricing_raised_still_returns_a_reason():
    """`_offer` swallows its own errors; the diagnosis does not rely on that.

    This is the only test of that guard, and has to be a unit test: through the
    real proposer `_offer` catches every pricing error first, so an end-to-end
    "pricing broke mid-diagnosis" test passed with the guard deleted and was
    removed for it. Mutation: delete the `try/except` around the budget
    sentence in `_no_contract_reason` and this raises.
    """
    from tests.test_opening_drive import DAY, _quote, _reading, _snapshot

    q = _quote(404.0, "C", DAY + dt.timedelta(days=2), bid=1.08, ask=1.10,
               delta=0.45)

    def boom(_):
        raise RuntimeError("pricing broke")

    line = app_module._no_contract_reason(
        _reading(), _snapshot([q]), priced=[q], offer=boom, budget=125.0)

    assert GENERIC in line, line
