"""The preview gate's verdict claims no more than its reads measured.

``scripts/webull_preview.py`` ends with one sentence the operator acts on: "this
run placed nothing". The audit of 2026-09-22 (BLIND-RUN-BCD-W6, survivors 71-74,
85, 86) found six ways that sentence, or the exit code beside it, could be
printed on evidence that did not support it -- or not printed at all when the
script had the evidence in hand. Each test below is named after one of them and
was watched failing on the code it describes before the fix went in.

**Nothing here reaches a network, and nothing here touches the live bot's data
directory.** The venue is a scripted fake whose mutating calls record and raise,
every ``main`` run is pointed at a ``tmp_path`` data directory through
``TBOT_DATA_DIR``, and ``load_dotenv`` is replaced so the repository's ``.env``
is never read into the test process.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import pathlib
import sys

import pytest

from tbot.broker.webull import WebullBroker
from tbot.market_calendar import ET
from tbot.ops import instance_lock

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "webull_preview.py"

TRADING_TS = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)   # a Thursday, mid-session
CREDS = dict(app_key="k", app_secret="s", account_id="ACC",
             endpoint="api.sandbox.webull.com")
OCC = "TSLA260918C00380000"


def _load():
    # Registered in sys.modules before exec: the script defines dataclasses,
    # which resolve annotations through sys.modules[cls.__module__].
    spec = importlib.util.spec_from_file_location("webull_preview_w6", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


probe = _load()


# --------------------------------------------------------------- the fixtures
class Resp:
    def __init__(self, body, status_code: int | None = 200):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


EMPTY = Resp({"data": []})
PREVIEW_OK = Resp({"estimated_cost": "142.00", "estimated_fee": "0.65"})


def _row(coid, oid, status, filled=None):
    row = {"client_order_id": coid, "order_id": oid, "order_status": status}
    if filled is not None:
        row["filled_quantity"] = filled
    return row


class Venue:
    """A scripted ``OrderOperationV3``: reads are scripted, mutations raise.

    ``open_reads`` and ``history_reads`` are lists of *reads*, one per book
    read, and each read is a list of pages. A page is what one call returns;
    when a read has more than one page, every page but the last carries a
    ``pagination_key`` naming the next, the way the SDK documents the v3
    protocol ("pagination key from the previous page response; not returned on
    the last page").
    """

    def __init__(self, *, open_reads=None, history_reads=None, previews=None):
        self._open = self._paged(open_reads or [[EMPTY], [EMPTY]])
        self._history = (None if history_reads is None
                         else self._paged(history_reads))
        self._previews = list(previews or [])
        self.calls: list[str] = []
        self.previewed: list[dict] = []

    @staticmethod
    def _paged(reads):
        out = []
        for pages in reads:
            chained = []
            for i, page in enumerate(pages):
                if isinstance(page, Resp) and i < len(pages) - 1:
                    page = Resp({**page._body, "pagination_key": f"k{i + 1}"},
                                page.status_code)
                chained.append(page)
            out.append(chained)
        return out

    @staticmethod
    def _answer(value):
        if isinstance(value, BaseException):
            raise value
        return value

    def _page(self, reads, pagination_key):
        index = 0 if pagination_key is None else int(pagination_key[1:])
        page = reads[0][index]
        if index == len(reads[0]) - 1 and len(reads) > 1:
            reads.pop(0)          # this read is finished; the next call is a new read
        return self._answer(page)

    def list_order_open(self, account_id, pagination_key=None):
        self.calls.append("list_order_open")
        return self._page(self._open, pagination_key)

    def list_order_history(self, account_id, start_time=None, end_time=None,
                           pagination_key=None):
        self.calls.append("list_order_history")
        if self._history is None:
            raise RuntimeError("HTTP 500 order history unavailable")
        return self._page(self._history, pagination_key)

    def preview_order(self, account_id, new_orders):
        self.calls.append("preview_order")
        self.previewed.append(new_orders[0])
        item = self._previews.pop(0) if self._previews else PREVIEW_OK
        return self._answer(item)

    def place_order(self, *a, **k):
        self.calls.append("place_order")
        raise AssertionError("the preview gate placed an order")

    def cancel_order(self, *a, **k):
        self.calls.append("cancel_order")
        raise AssertionError("the preview gate cancelled an order")

    def replace_order(self, *a, **k):
        self.calls.append("replace_order")
        raise AssertionError("the preview gate replaced an order")


def broker(venue) -> WebullBroker:
    return WebullBroker(**CREDS, orders=venue, clock=lambda: TRADING_TS)


def experiment(venue):
    """``run_experiment`` over the bodies ``main`` would build, via ``main``'s own
    builder, so a fixture cannot drift from what the operator runs."""
    b = broker(venue)
    built = probe.build_bodies(b, OCC, entry_limit=1.42, stop=0.71, offer=0.70,
                               quantity=1)
    return probe.run_experiment(b, CREDS["account_id"], built.bases,
                                probe.build_probes(built.protective["stop_price"]))


@pytest.fixture
def run_main(monkeypatch, tmp_path):
    """``main`` against a fake venue, a private data directory and no ``.env``."""
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(probe, "load_dotenv", lambda *a, **k: 0)
    monkeypatch.setattr(probe, "webull_credentials",
                        lambda env: dict(CREDS, region="us"))

    def go(venue, *argv):
        monkeypatch.setattr(probe, "WebullBroker",
                            lambda **kw: broker(venue))
        return probe.main(["--occ", OCC, *argv])
    go.data_dir = tmp_path
    return go


# ------------------------------------------------ 71: an error envelope on 200
def test_an_error_envelope_on_a_200_was_read_as_an_empty_book():
    """A 200 that carries no order list is not a venue with no orders.

    ``_order_rows`` returns ``[]`` for any mapping it does not recognise, so a
    ``{"code": "SESSION_EXPIRED"}`` answered with HTTP 200 fingerprinted as
    ``()`` -- "this account has no open orders" -- at both ends, and the script
    printed "identical before and after, so this run placed nothing" on two
    reads that never returned an order list.
    """
    for envelope in ({"code": "SESSION_EXPIRED", "message": "token invalid"},
                     {"data": None}, "maintenance", [1, 2]):
        venue = Venue(open_reads=[[Resp(envelope)], [Resp(envelope)]])
        assert probe.open_order_fingerprint(broker(venue), "ACC") is None, envelope
        exp = experiment(venue)
        assert exp.book == probe.BOOK_UNKNOWN, envelope
        assert venue.calls.count("preview_order") == 0, envelope
        assert probe.exit_code(exp) == probe.EXIT_BOOK_UNKNOWN
        assert not any("placed nothing" in line for line in probe.interpret(exp))

    # And the other direction: every shape the adapter has observed live still
    # reads, so the guard does not turn a real empty book into UNKNOWN.
    for shape in ({"data": []}, [], {"orders": []}, {"items": []},
                  {"order_list": []}):
        venue = Venue(open_reads=[[Resp(shape)]])
        assert probe.open_order_fingerprint(broker(venue), "ACC") == (), shape


# ------------------------------------- 72: the measurement is narrower than the claim
def test_an_order_that_filled_between_the_reads_was_certified_as_never_placed():
    """An order that was placed and then filled leaves no open row.

    Only ``list_order_open`` was read, so a preview that created an order which
    then filled, was rejected or was cancelled between the two reads left the
    open book identical -- and the script said "this run placed nothing" and
    exited 0. Order history is where a terminal order shows up
    (``broker/webull.py``, reconcile), so it is read at both ends too.
    """
    filled = Resp({"data": [_row("x" * 32, "WB-1", "FILLED", "1")]})
    venue = Venue(history_reads=[[EMPTY], [filled]])
    exp = experiment(venue)
    assert exp.book == probe.BOOK_UNCHANGED          # the open book never moved
    assert exp.history == probe.BOOK_CHANGED
    assert probe.exit_code(exp) == probe.EXIT_BOOK_CHANGED
    text = " ".join(probe.interpret(exp))
    assert "placed nothing" not in text
    assert "ORDER HISTORY CHANGED" in text

    # Both reads identical: the claim is earned and still made.
    quiet = Venue(history_reads=[[EMPTY], [EMPTY]])
    exp = experiment(quiet)
    assert exp.history == probe.BOOK_UNCHANGED
    assert probe.exit_code(exp) == probe.EXIT_OK
    assert any("placed nothing" in line for line in probe.interpret(exp))


def test_the_placed_nothing_claim_survived_an_unreadable_order_history():
    """History that cannot be read withdraws the claim; it does not fake it.

    The open book can still say that nothing this run created is *resting*.
    It cannot say nothing was placed, and the reading must name the gap.
    """
    venue = Venue(history_reads=None)                # every history read fails
    exp = experiment(venue)
    assert exp.book == probe.BOOK_UNCHANGED
    assert exp.history == probe.BOOK_UNKNOWN
    text = " ".join(probe.interpret(exp))
    assert "placed nothing" not in text
    assert "not ruled out" in text


def test_the_second_page_of_open_orders_was_never_read():
    """``list_order_open`` is paged; one call is one page, not the book.

    The fingerprint read the first page only, so an order that appeared on the
    second page left the fingerprint unchanged.
    """
    a = Resp({"data": [_row("a" * 32, "1", "SUBMITTED")]})
    b = Resp({"data": [_row("b" * 32, "2", "SUBMITTED")]})
    b_plus = Resp({"data": [_row("b" * 32, "2", "SUBMITTED"),
                            _row("c" * 32, "3", "SUBMITTED")]})
    venue = Venue(open_reads=[[a, b], [a, b_plus]],
                  history_reads=[[EMPTY], [EMPTY]])
    exp = experiment(venue)
    assert len(exp.before) == 2
    assert exp.book == probe.BOOK_CHANGED
    assert probe.exit_code(exp) == probe.EXIT_BOOK_CHANGED


def test_a_paging_loop_was_read_as_a_complete_book():
    """A pagination key that never ends is not a book that was read."""
    class Looping(Venue):
        def list_order_open(self, account_id, pagination_key=None):
            self.calls.append("list_order_open")
            return Resp({"data": [], "pagination_key": "same"})

    assert probe.open_order_fingerprint(broker(Looping()), "ACC") is None


# ---------------------------------------- 73: the bot trades the same account
def test_the_probe_ran_while_the_bot_was_trading_the_same_account(run_main):
    """The bot's own orders move the book the probe is watching.

    Run in session beside the launchd bot, the bot's DAY limits appear and
    disappear between the two reads: BOOK_CHANGED, exit 4 and "something rested
    that nobody placed" -- a false accusation against the venue -- or, the other
    way, a bot cancel that masks an order a preview created. The script now
    refuses before anything is sent while the data directory's lock is held.
    """
    held = instance_lock.InstanceLock(run_main.data_dir).acquire()
    try:
        venue = Venue(history_reads=[[EMPTY], [EMPTY]])
        assert run_main(venue) == probe.EXIT_BOT_RUNNING
        assert venue.calls == []                     # nothing read, nothing sent
    finally:
        held.release()

    # Requirement zero, the other direction: with the lock free the gate runs
    # exactly as before and can still come back clean.
    venue = Venue(history_reads=[[EMPTY], [EMPTY]])
    assert run_main(venue) == probe.EXIT_OK
    assert venue.calls.count("preview_order") == 5


def test_an_unreadable_lock_was_taken_to_mean_the_bot_was_not_running(
        run_main, monkeypatch):
    """"I could not tell" is never "nobody is running"."""
    monkeypatch.setattr(probe.instance_lock, "peek",
                        lambda d: instance_lock.Peek(instance_lock.UNDETERMINED,
                                                     reason="EACCES"))
    venue = Venue()
    assert run_main(venue) == probe.EXIT_BOT_RUNNING
    assert venue.calls == []


# --------------------------------- 74: the previewed stop is not protect()'s stop
def test_the_previewed_stop_was_rounded_the_other_way_from_the_one_protect_sends(
        run_main):
    """P1 was ``_order_payload`` plus overrides, and its stop rounded down.

    ``_protective_payload`` -- the body ``protect()`` actually sends -- rounds
    the stop *up*. For ``--stop 0.715`` the gate previewed 0.71 while protect()
    would send 0.72, under a comment claiming "what is previewed is exactly what
    would be placed". P1 must now equal protect()'s body, field for field.
    """
    b = broker(Venue())
    stop, offer = probe.protective_prices(1.42, 0.715, None)
    sent = b._protective_payload(b._protective_contract(OCC), "c" * 32, 1, 0.715,
                                 offer)
    assert f"{stop:.2f}" == sent["stop_price"] == "0.72"

    venue = Venue(history_reads=[[EMPTY], [EMPTY]])
    assert run_main(venue, "--limit", "1.42", "--stop", "0.715") == probe.EXIT_OK
    p1 = venue.previewed[1]
    fresh = broker(Venue())
    expected = fresh._protective_payload(fresh._protective_contract(OCC),
                                         p1["client_order_id"], 1, 0.715, offer)
    assert p1 == expected


def test_a_probe_body_that_drifted_from_protect_was_previewed_anyway():
    """A future change to either builder must stop the run, not pass silently."""
    b = broker(Venue())
    built = probe.build_bodies(b, OCC, entry_limit=1.42, stop=0.71, offer=0.70,
                               quantity=1)
    probes = probe.build_probes(built.protective["stop_price"])
    assert probe.drift_from_protect(built.bases, probes, built.protective) == set()
    moved = dict(built.protective, time_in_force="GTC")
    assert probe.drift_from_protect(built.bases, probes, moved) == {"time_in_force"}


# ----------------------------------------- 85: an interrupt threw the verdict away
def test_an_interrupted_probe_run_threw_away_the_book_it_had_just_read(capsys):
    """Ctrl-C mid-run re-read the book and then discarded it.

    The ``finally`` read the open orders again and the exception carried on
    past it, so the operator got a traceback and no verdict on the one question
    that outranks every other: did the account change.
    """
    venue = Venue(previews=[PREVIEW_OK, KeyboardInterrupt()],
                  history_reads=[[EMPTY], [EMPTY]])
    with pytest.raises(KeyboardInterrupt):
        experiment(venue)
    out = capsys.readouterr().out
    assert venue.calls.count("list_order_open") == 2
    assert "INTERRUPTED during P1" in out
    assert "open-order book across the run: UNCHANGED" in out
    assert "placed nothing" in out


# ------------------------------------------- 86: unusable input escaped exit 5
@pytest.mark.parametrize("argv", [
    ("--limit", "inf"), ("--stop", "inf"), ("--stop-limit", "inf"),
    ("--limit", "nan"), ("--limit", "0"),
    ("--stop", "0.004", "--stop-limit", "0.003"),
    ("--quantity", "0"), ("--quantity", "-1"),
])
def test_an_unusable_price_escaped_as_a_traceback_instead_of_exit_5(run_main, argv):
    """Refused before anything is read or sent, with the documented exit code.

    ``--limit inf`` raised OverflowError out of ``round_to_tick``; ``--stop
    0.004`` passed the positivity check and then rounded to 0.00; ``--quantity
    0`` was never looked at. All failed closed, but as tracebacks.
    """
    venue = Venue()
    assert run_main(venue, *argv) == probe.EXIT_UNUSABLE_PRICES
    assert venue.calls == []


def test_a_sub_tick_stop_rounded_to_zero_and_was_called_a_price():
    """The positivity check ran before rounding, so 0.003 passed and sent 0.00.

    Asserted on ``protective_prices`` itself and not only through ``main``:
    ``main`` also catches the adapter's own refusal, so a regression here would
    still exit 5 there while handing any other caller a zero stop.
    """
    with pytest.raises(ValueError, match="stop limit"):
        probe.protective_prices(1.0, 0.004, 0.003)
    with pytest.raises(ValueError, match="entry limit"):
        probe.protective_prices(float("inf"), 0.50, None)
    with pytest.raises(ValueError):
        probe.protective_prices(float("inf"), None, None)   # not OverflowError


def test_the_price_guard_refused_prices_that_were_always_usable():
    """Requirement zero: the tightened guard leaves every usable input alone."""
    assert probe.protective_prices(1.42, None, None) == (0.71, 0.70)
    assert probe.protective_prices(1.42, 0.70, 0.69) == (0.70, 0.69)
    assert probe.protective_prices(5.00, 2.50, 2.45) == (2.50, 2.45)
    with pytest.raises(ValueError):
        probe.protective_prices(0.02, None, None)   # half a cent is not a stop
