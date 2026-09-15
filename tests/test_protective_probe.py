"""The probe that asks the venue what it accepts, tested the way it has to run.

``scripts/webull_preview.py`` is the only thing in this repository that talks to
a live venue by hand, and step 2 of the standing-sell build turns it into an
experiment: five non-mutating previews whose answers decide whether a protective
``STOP_LOSS_LIMIT`` is a thing this account can rest at all. Three independent
documents say options accept it. Zero measurements do -- no order of any type
has ever been placed through this adapter -- and the installed SDK is not an
oracle, because its typed order-type enum sits on the deprecated v1 path while
the v3 path this repo uses is a dict passthrough that validates nothing. The
server is the only authority, and this is how it gets asked without money on the
table.

**Nothing in this file reaches a network.** The venue is a scripted fake whose
``place_order``, ``cancel_order`` and ``replace_order`` record the call and then
raise, so a probe that mutates anything fails here rather than at the venue.

Every test is named after a mistake. They are mistakes that did *not* happen,
which is the only reason the names are in the past tense: each one is a way this
script could be edited into something that either places an order or returns an
answer nobody can read, and an uninterpretable result is worse than none.
"""

from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import pathlib
import sys

import pytest

from tbot.broker.webull import WebullBroker
from tbot.compute.repricer import round_to_tick, tick_size
from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "webull_preview.py"

TRADING_TS = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)   # a Thursday, mid-session
CREDS = dict(app_key="k", app_secret="s", account_id="ACC",
             endpoint="api.sandbox.webull.com")


def _load():
    """Import the script by path.

    ``sys.modules`` is populated before ``exec_module`` because the script
    defines dataclasses, and ``dataclasses`` resolves a class's annotations
    through ``sys.modules[cls.__module__]`` -- which raises ``AttributeError``
    on a module that is mid-execution and unregistered. The same reason
    ``test_validate_requirements`` does it this way.
    """
    spec = importlib.util.spec_from_file_location("webull_preview", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


probe = _load()


# --------------------------------------------------------------- the fixtures
class Resp:
    def __init__(self, body, status_code: int = 200):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


PREVIEW_OK = Resp({"estimated_cost": "142.00", "estimated_fee": "0.65"})


class FakeVenue:
    """A scripted ``OrderOperationV3`` that cannot mutate anything.

    ``place_order``, ``cancel_order`` and ``replace_order`` append their name to
    ``calls`` *and then* raise. The recording matters: the probe catches broad
    exceptions so that one refusal does not end the experiment, so a raise alone
    could be swallowed into a REFUSED row and read as a result. The call log is
    the thing the tests assert on.
    """

    def __init__(self, *, previews=None, open_orders=None):
        self._previews = list(previews or [])
        self._open = list(open_orders or [Resp({"data": []})])
        self.previewed: list[dict] = []
        self.calls: list[str] = []

    @staticmethod
    def _answer(value):
        if isinstance(value, Exception):
            raise value
        return value

    def preview_order(self, account_id, new_orders):
        self.calls.append("preview_order")
        self.previewed.append(new_orders[0])
        item = self._previews.pop(0) if self._previews else PREVIEW_OK
        return self._answer(item)

    def list_order_open(self, account_id):
        self.calls.append("list_order_open")
        item = self._open.pop(0) if len(self._open) > 1 else self._open[0]
        return self._answer(item)

    def place_order(self, *args, **kwargs):
        self.calls.append("place_order")
        raise AssertionError("the probe placed an order")

    def cancel_order(self, *args, **kwargs):
        self.calls.append("cancel_order")
        raise AssertionError("the probe cancelled an order")

    def replace_order(self, *args, **kwargs):
        self.calls.append("replace_order")
        raise AssertionError("the probe replaced an order")


def quote() -> OptionQuote:
    """A quote whose OCC symbol and whose fields agree.

    ``_resolve_contract`` refuses to trade through a disagreement between the
    two, so a fixture that disagrees would fail every test below for a reason
    that has nothing to do with the probe.
    """
    return OptionQuote(
        occ_symbol="TSLA260918C00380000", root="TSLA", expiry=dt.date(2026, 9, 18),
        right="C", strike=380.0, bid=1.38, ask=1.42, bid_size=50, ask_size=50,
        last=1.40, volume=1000, open_interest=3000, iv=0.45, delta=0.12,
        gamma=0.01, theta=-0.6, vega=0.3,
    )


def broker(venue: FakeVenue) -> WebullBroker:
    return WebullBroker(**CREDS, orders=venue, clock=lambda: TRADING_TS)


def bases(b: WebullBroker, *, entry: float = 1.42, offer: float = 0.69) -> dict:
    """The two bodies every probe is a variant of, built by the adapter itself.

    Mirrors what ``main`` does. A second hand-written body here would be a
    parallel predicate and could drift from the one that trades, which is the
    whole reason the script uses ``_order_payload`` at all.
    """
    buy = OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
                      limit_price=entry, submitted_at=TRADING_TS)
    sell = OrderIntent(legs=[Leg(quote=quote(), side=Side.SELL)], quantity=1,
                       limit_price=offer, submitted_at=TRADING_TS)
    return {
        probe.BASE_ENTRY: b._order_payload(buy, "e" + "0" * 31),
        probe.BASE_PROTECT: b._order_payload(sell, "p" + "0" * 31),
    }


def experiment(venue: FakeVenue, **kw):
    b = broker(venue)
    return probe.run_experiment(b, CREDS["account_id"], bases(b, **kw),
                                probe.build_probes("0.70"))


def _by_name(exp) -> dict:
    return {r.probe.name: r for r in exp.results}


# ------------------------------------------------------------------ the body
def test_the_probe_invented_its_own_order_body_instead_of_using_the_adapters():
    """Every probe is the adapter's payload plus a named, printed delta.

    The point of previewing at all is that what is previewed is exactly what
    would be placed. A probe that builds its own dict proves nothing about the
    order the engine would send: the legs, the OCC round-trip guard, the
    non-standard-root refusal and the tick rounding all live in
    ``_order_payload``, and a second body would silently skip every one of them.
    So each probe may only *set* and *drop* fields it declares, and this asserts
    the declaration is the whole of the difference.
    """
    b = broker(FakeVenue())
    base = bases(b)
    for p in probe.build_probes("0.70"):
        body = probe.probe_body(base, p)
        origin = base[p.base]
        changed = {k for k in set(body) | set(origin)
                   if body.get(k, None) != origin.get(k, None)}
        assert changed == set(p.sets) | set(p.drops), p.name
        # The legs are the part that names the contract. They are never a
        # variant field, and an identity check is the strongest statement of it.
        assert body["legs"] == origin["legs"], p.name


def test_the_control_differed_from_the_stop_probe_in_more_than_position_intent():
    """P2 exists to make a refusal of P1 readable, and only if it is a control.

    Without it, HTTP 417 on P1 cannot be told apart from "this account has no
    position to close". That inference holds only while ``position_intent`` is
    the single difference between the two bodies -- change a second field and
    the pair stops being an experiment and becomes two unrelated questions.
    """
    b = broker(FakeVenue())
    base = bases(b)
    ps = {p.name: p for p in probe.build_probes("0.70")}
    p1 = probe.probe_body(base, ps["P1"])
    p2 = probe.probe_body(base, ps["P2"])
    differ = {k for k in set(p1) | set(p2) if p1.get(k, None) != p2.get(k, None)}
    assert differ == {"position_intent"}
    assert p2["position_intent"] == "BUY_TO_OPEN"
    assert p1["position_intent"] == "SELL_TO_CLOSE"


def test_a_stop_loss_probe_carried_a_limit_price_of_zero():
    """Unknown is not zero, and "this order has no limit" is not "limit 0.00".

    P4 asks what the venue does with its own documented contradiction: the
    options page calls ``STOP_LOSS`` a triggered *market* order while the same
    page says MARKET is unsupported on options. A ``limit_price`` of ``"0.00"``
    left in the body would make the answer meaningless -- the venue would be
    refusing a zero price, not a missing one -- and would be the same mistake as
    reading Yahoo's absent bid size as a size of zero.
    """
    b = broker(FakeVenue())
    base = bases(b)
    ps = {p.name: p for p in probe.build_probes("0.70")}
    p4 = probe.probe_body(base, ps["P4"])
    assert "limit_price" not in p4
    assert p4["order_type"] == "STOP_LOSS"
    assert p4["stop_price"] == "0.70"
    for p in probe.build_probes("0.70"):
        body = probe.probe_body(base, p)
        for field in ("limit_price", "stop_price"):
            assert body.get(field, "1.00") not in ("0", "0.0", "0.00", 0, 0.0), (
                f"{p.name} carries a {field} of zero")


def test_a_probe_dropped_a_field_the_payload_no_longer_has():
    """A variant that edits a field the adapter stopped sending is a silent no-op.

    ``_order_payload`` is allowed to change. When it does, a probe still naming
    a field that has gone is describing an order shape that no longer exists,
    and dropping it would quietly succeed. It has to fail loudly instead.
    """
    b = broker(FakeVenue())
    base = bases(b)
    ghost = probe.Probe(name="PX", base=probe.BASE_PROTECT,
                        question="a field that is not there any more",
                        drops=("stop_trigger_style",))
    with pytest.raises(ValueError, match="stop_trigger_style"):
        probe.probe_body(base, ghost)


def test_the_prices_the_probe_sends_are_not_on_a_tick():
    """A stop off the grid is refused for arithmetic, and that answers nothing.

    US options tick at $0.01 below $3.00 and $0.05 at or above (EC-19), and
    ``round_to_tick`` exists because ``0.29 / 0.01`` is 28.999999999999996 in
    binary floating point -- which took an on-tick $0.29 sell limit to $0.28.
    A probe refused because its price is not quotable would be recorded as the
    venue refusing the *order type*, which is exactly the uninterpretable result
    this step is meant to avoid.
    """
    stop, offer = probe.protective_prices(1.42, None, None)
    assert stop == round_to_tick(stop, "down")
    assert offer == round_to_tick(offer, "down")
    assert offer <= stop < 1.42

    # AND THE DIRECTION, on a price that is OFF the grid.
    #
    # The assertions above were written against an entry of 1.42, whose half is
    # 0.71 -- already on the $0.01 grid, where rounding up and rounding down are
    # the same number. Flipping BOTH round_to_tick calls in protective_prices to
    # "up" left every test in this module green, which means the docstring's
    # central claim ("both round down, which is the direction that fills") was
    # unguarded.
    #
    # 1.43 halves to 0.715, which is not on the grid: down gives 0.71 and up
    # gives 0.72. A protective sell that rounds UP is a stop that triggers later
    # than the rule says and an offer that rests above the bid unfilled -- the
    # same tick-rounding failure CLAUDE.md section 4 already records for buy
    # limits, on the side where it costs a position rather than a fill.
    off_grid, off_offer = probe.protective_prices(1.43, None, None)
    assert off_grid == 0.71, (
        f"a 1.43 entry gives a 0.715 stop; rounding down is 0.71 and this "
        f"returned {off_grid} -- the stop rounds toward the trigger, not away")
    assert off_offer == round_to_tick(0.71 - tick_size(0.71), "down")


def test_the_protective_limit_was_offered_above_its_own_stop():
    """A sell that offers above its trigger is not a protective order at all.

    STOP_LOSS_LIMIT triggers and then *offers*. On a sell, an offer above the
    trigger price can never fill at the moment it fires, so the order would rest
    unfilled by construction -- protection that is decorative. Refused before
    anything is sent, because a preview that returns a cost for it would be read
    as a working design.
    """
    with pytest.raises(ValueError, match="above"):
        probe.protective_prices(1.42, 0.70, 0.80)
    for bad in (0.0, -0.05, float("nan")):
        with pytest.raises(ValueError):
            probe.protective_prices(1.42, bad, None)


# ----------------------------------------------------------- the experiment
def test_the_probe_placed_an_order():
    """The one failure that costs money. Nothing here may mutate the venue.

    ``preview_order`` is documented non-mutating and was verified as such
    against this account on 2026-09-14: it returned an estimated cost and fee
    and ``list_order_open`` stayed empty. Every other call on the order API is
    off limits from this script, and the fake raises on all three.
    """
    venue = FakeVenue()
    exp = experiment(venue)
    assert len(exp.results) == 5
    assert set(venue.calls) == {"list_order_open", "preview_order"}
    assert "place_order" not in venue.calls
    assert "cancel_order" not in venue.calls
    assert "replace_order" not in venue.calls


def test_the_probes_ran_before_the_book_could_be_read():
    """Read the open orders, probe, read them again. In that order, or not at all.

    Only an unchanged book *across* the probes is evidence that nothing was
    placed. Reading it once afterwards proves nothing: the account may have had
    an order resting before the script started, and a probe that created one
    would look identical.
    """
    venue = FakeVenue()
    experiment(venue)
    assert venue.calls[0] == "list_order_open"
    assert venue.calls[-1] == "list_order_open"
    assert venue.calls.count("list_order_open") == 2
    assert venue.calls.count("preview_order") == 5


def test_one_refusal_ended_the_experiment():
    """A 417 is a result. The remaining questions still have to be asked.

    A refusal of the stop-limit is the single most likely outcome and it is the
    answer, not a crash. If it stopped the run, the GTC question and the
    STOP_LOSS contradiction would go unasked and the operator would have to
    re-run against the venue to learn what one pass could have told them.
    """
    boom = RuntimeError("HTTP 417 OPENAPI_PARAM_ERR: invalid order_type")
    venue = FakeVenue(previews=[PREVIEW_OK, boom, PREVIEW_OK, PREVIEW_OK, PREVIEW_OK])
    exp = experiment(venue)
    rows = _by_name(exp)
    assert [r.probe.name for r in exp.results] == ["P0", "P1", "P2", "P3", "P4"]
    assert rows["P1"].outcome == probe.REFUSED
    assert "417" in rows["P1"].detail and "order_type" in rows["P1"].detail
    # Unknown is not zero: a call that never got an HTTP status carries None.
    assert rows["P1"].status_code is None
    assert all(rows[n].outcome == probe.ACCEPTED for n in ("P0", "P2", "P3", "P4"))
    assert exp.book == probe.BOOK_UNCHANGED
    assert probe.exit_code(exp) == 0


def test_a_non_200_preview_was_read_as_acceptance():
    """The venue answering "no" with a body is still answering no.

    ``_body`` already refuses a non-200 for exactly this reason. A preview that
    returns 417 and a message is the most informative outcome the probe can get,
    and recording it as ACCEPTED because a response object came back would turn
    the most useful answer into the most dangerous one.
    """
    venue = FakeVenue(previews=[PREVIEW_OK,
                                Resp({"msg": "invalid order_type"}, status_code=417),
                                PREVIEW_OK, PREVIEW_OK, PREVIEW_OK])
    rows = _by_name(experiment(venue))
    assert rows["P1"].outcome == probe.REFUSED
    assert rows["P1"].status_code == 417
    assert "invalid order_type" in rows["P1"].detail


def test_an_unreadable_open_order_list_was_reported_as_unchanged():
    """An unreadable book is UNKNOWN, never empty and never "unchanged".

    The same rule ``reconcile`` is built on: returning an empty list on a
    network error would declare the venue empty and open the desk on no
    evidence. Here it is worse, because "unchanged" would be a positive claim
    that nothing was placed, made on a read that failed.

    And if the book cannot be read *before* the probes, the probes do not run at
    all. Not losing outranks making: a preview is believed to be non-mutating,
    but belief is not the standard, and an experiment whose control cannot be
    read is one whose result cannot be trusted either way.
    """
    down = RuntimeError("ConnectionError: read timed out")

    before_blind = FakeVenue(open_orders=[down])
    exp = experiment(before_blind)
    assert exp.book == probe.BOOK_UNKNOWN
    assert exp.results == ()
    assert before_blind.calls.count("preview_order") == 0
    assert probe.exit_code(exp) == probe.EXIT_BOOK_UNKNOWN

    after_blind = FakeVenue(open_orders=[Resp({"data": []}), down])
    exp = experiment(after_blind)
    assert exp.book == probe.BOOK_UNKNOWN
    assert exp.after is None
    assert all(r.outcome == probe.ACCEPTED for r in exp.results)
    assert probe.exit_code(exp) == probe.EXIT_BOOK_UNKNOWN

    non_200 = FakeVenue(open_orders=[Resp({"data": []}, status_code=500)])
    assert experiment(non_200).book == probe.BOOK_UNKNOWN


def test_a_new_open_order_after_the_probes_went_unnoticed():
    """The loudest outcome this script has. Something rested that nobody placed.

    If it ever fires, ``preview_order`` is not what it is documented to be and
    the account has a live order on it. It outranks every other exit code,
    including a refused baseline, because it is the only one that is about money
    rather than about an answer.
    """
    appeared = Resp({"data": [{"client_order_id": "abc", "order_id": "WB-9",
                               "order_status": "SUBMITTED"}]})
    venue = FakeVenue(open_orders=[Resp({"data": []}), appeared])
    exp = experiment(venue)
    assert exp.book == probe.BOOK_CHANGED
    assert probe.exit_code(exp) == probe.EXIT_BOOK_CHANGED
    # Spelled with its prefix on purpose: "UNCHANGED" contains "CHANGED", and
    # an assertion that passes on the happy path is not an assertion.
    assert "across the run: CHANGED" in probe.render_table(exp)
    assert any("nobody placed" in line for line in probe.interpret(exp))

    # A fill on an order that was already there is a change too: the fingerprint
    # is the identity *and* the state, not just the count.
    filled = Resp({"data": [{"client_order_id": "abc", "order_id": "WB-9",
                             "order_status": "FILLED", "filled_quantity": "1"}]})
    moved = FakeVenue(open_orders=[appeared, filled])
    assert experiment(moved).book == probe.BOOK_CHANGED

    # Re-ordered rows are the same book. A venue is not promising a row order.
    two = [{"client_order_id": "a", "order_id": "1", "order_status": "SUBMITTED"},
           {"client_order_id": "b", "order_id": "2", "order_status": "SUBMITTED"}]
    same = FakeVenue(open_orders=[Resp({"data": two}),
                                  Resp({"data": list(reversed(two))})])
    assert experiment(same).book == probe.BOOK_UNCHANGED


# ------------------------------------------------------------- the reporting
def test_the_table_omitted_the_probes_that_refused():
    """Record all five answers whichever way they come out.

    The refusals are the measurement. A table that prints only what succeeded
    would leave the operator with the impression that the unprinted probes were
    never asked, and step 9 of this build is "write the measurements down".
    """
    boom = RuntimeError("HTTP 417 OPENAPI_PARAM_ERR")
    venue = FakeVenue(previews=[PREVIEW_OK, boom, boom, PREVIEW_OK, boom])
    table = probe.render_table(experiment(venue))
    for name in ("P0", "P1", "P2", "P3", "P4"):
        assert name in table
    assert table.count(probe.REFUSED) == 3
    assert table.count(probe.ACCEPTED) == 2
    assert "STOP_LOSS_LIMIT" in table and "GTC" in table
    # The question each row answers, not only its verdict: a table of codes
    # needs the script beside it to mean anything a week later.
    for p in probe.build_probes("0.70"):
        assert p.question in table


def test_the_table_showed_a_field_the_probe_inherited_as_absent():
    """The columns are read off the body that was sent, not rebuilt from the delta.

    Found by looking at the rendered output rather than at a test: the table
    reconstructed its cells from ``Probe.sets``, so every field a probe
    *inherited* from ``_order_payload`` printed as a dash. P1, P2 and P3 all
    carry a limit price and all three showed "-", which made them
    indistinguishable from P4 -- whose whole question is that it carries none.
    A table that renders the one real difference as the same character in every
    row is the kind of output that gets written down wrong in step 9.
    """
    exp = experiment(FakeVenue(), offer=0.69)
    rows = {line.split()[0]: line for line in probe.render_table(exp).splitlines()
            if line[:2] in ("P0", "P1", "P2", "P3", "P4")}
    assert "0.69" in rows["P1"] and "0.70" in rows["P1"]   # limit, then stop
    assert "0.69" in rows["P3"]
    assert "0.69" not in rows["P4"]                        # no limit price at all
    assert "0.70" in rows["P4"]                            # but it does carry a stop
    assert "0.70" not in rows["P0"] and "0.69" not in rows["P0"]
    # And the record kept beside each answer is the body itself.
    sent = {r.probe.name: r.sent for r in exp.results}
    assert "limit_price" not in sent["P4"]
    assert sent["P1"]["limit_price"] == "0.69"


def test_a_refused_baseline_was_read_as_an_answer_about_the_stop():
    """P0 is the body this account already accepted. Without it nothing reads.

    If the proven LIMIT/BUY_TO_OPEN body is refused today then the credentials,
    the account or the contract have moved, and every refusal below it says
    nothing about ``STOP_LOSS_LIMIT``. The reading has to say so rather than
    reporting four independent failures.
    """
    boom = RuntimeError("HTTP 401 unauthorised")
    venue = FakeVenue(previews=[boom, boom, boom, boom, boom])
    exp = experiment(venue)
    assert probe.exit_code(exp) == probe.EXIT_BASELINE_REFUSED
    text = " ".join(probe.interpret(exp))
    assert "P0" in text
    assert "STOP_LOSS_LIMIT" not in text.split("P0", 1)[0]
    assert "nothing below it is interpretable" in text.lower()

    # P1 refused and the control accepted: the order type is not the objection.
    venue = FakeVenue(previews=[PREVIEW_OK, boom, PREVIEW_OK, PREVIEW_OK, PREVIEW_OK])
    text = " ".join(probe.interpret(experiment(venue)))
    assert "position_intent" in text or "close" in text

    # Both refused: the objection is the order type or the stop price field.
    venue = FakeVenue(previews=[PREVIEW_OK, boom, boom, PREVIEW_OK, PREVIEW_OK])
    text = " ".join(probe.interpret(experiment(venue)))
    assert "STOP_LOSS_LIMIT" in text

    # Everything accepted: still not a licence to arm. Step 4 ships inert.
    text = " ".join(probe.interpret(experiment(FakeVenue())))
    assert "preview" in text.lower()


def test_main_built_the_experiment_and_never_ran_it():
    """A component that is built, tested and never called is not a feature.

    The reflection log had no writer and the calibrator had no caller, and both
    had passing tests. Everything above this line tests functions; this asserts
    that ``main`` -- the only thing the operator runs -- actually calls them, by
    reading the call graph rather than searching for a substring, because a
    substring search once called a *comment* a call site.
    """
    tree = ast.parse(SCRIPT.read_text())
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "main")
    called = {n.func.id for n in ast.walk(fn)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    for name in ("run_experiment", "render_table", "interpret", "exit_code",
                 "build_probes", "protective_prices"):
        assert name in called, f"main never calls {name}"
