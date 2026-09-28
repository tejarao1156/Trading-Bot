"""Account figures from the balance body the adapter already reads (RM-E, I29).

Design section 4.3. R14 (buying power and maintenance) will be tightened by the
venue's own figures, through ``min()`` and nowhere else (RM-G, not here). This
module's half is the adapter's: read the figures from the **same** balance body
``_refresh_balance`` already fetches (no new request), cache them with their
age, and say what "unknown" means as a **value the row chooses**:

* the sandbox row: an unknown figure is ``None`` -- the ledger alone decides,
  today's behaviour;
* the live row: an unknown figure is ``0.0`` -- "unknown is not room" -- and the
  reading says it was unknown, so the refusal can state its reason.

A reading older than twice ``_BALANCE_REFRESH_S`` is unknown. Nothing here
places, cancels or previews an order; the venue is a scripted fake.
"""
import datetime as dt
import math

import pytest

from tbot.broker import webull as wb_mod
from tbot.broker.base import BrokerError
from tbot.broker.webull import (
    DEFAULT_ENDPOINT,
    LIVE_ENDPOINT,
    LIVE_ENDPOINTS,
    LIVE_VENUE_LABEL,
    WebullBroker,
)
from tests.test_webull_broker import FakeVenue, Resp

T0 = dt.datetime(2026, 9, 3, 11, 0, tzinfo=dt.UTC)


class _Accounts:
    """A fake ``AccountV2`` that answers a scripted body and counts requests."""

    def __init__(self, body):
        self.body = body
        self.calls = 0

    def get_account_balance(self, account_id, *a, **kw):
        self.calls += 1
        if isinstance(self.body, Exception):
            raise self.body
        return Resp(self.body)


class _Clock:
    def __init__(self):
        self.wall = T0
        self.mono = 0.0

    def advance(self, seconds):
        self.wall += dt.timedelta(seconds=seconds)
        self.mono += seconds


def _adapter(body, *, live=False, clock=None, **kw):
    clock = clock or _Clock()
    common = dict(app_key="fake", app_secret="fake", account_id="ACC-FAKE",
                  orders=FakeVenue(), clock=lambda: clock.wall,
                  monotonic=lambda: clock.mono, sleep=lambda _s: None)
    if live:
        common.update(endpoint=LIVE_ENDPOINT, allowed_endpoints=LIVE_ENDPOINTS,
                      venue_label=LIVE_VENUE_LABEL)
    else:
        common.update(endpoint=DEFAULT_ENDPOINT)
    common.update(kw)
    adapter = WebullBroker(**common)
    adapter._account_api = _Accounts(body)
    return adapter, clock


BODY = {"total_cash_balance": "1000000.00", "day_buying_power": "4000000.00"}


def test_the_sandbox_row_reads_the_buying_power_the_body_carries():
    adapter, _ = _adapter(BODY)
    adapter.health()
    figures = adapter.account_figures()
    assert figures.buying_power == 4_000_000.0
    assert figures.buying_power_known is True
    assert figures.read_at == T0


def test_the_cash_balance_was_read_as_buying_power():
    """``total_cash_balance`` is a display figure ($1,000,000 against a $1,000
    mandate); only ``day_buying_power`` is a buying-power reading."""
    adapter, _ = _adapter({"total_cash_balance": "1000000.00"})
    adapter.health()
    figures = adapter.account_figures()
    assert figures.buying_power is None
    assert figures.buying_power_known is False


def test_an_unreported_venue_figure_was_read_as_room_on_the_live_row():
    adapter, _ = _adapter({"total_cash_balance": "1000.00"}, live=True)
    adapter.health()
    figures = adapter.account_figures()
    assert figures.buying_power == 0.0
    assert figures.buying_power_known is False, (
        "the refusal must be able to say the venue did not report it")
    assert figures.maintenance_excess == 0.0
    assert figures.maintenance_excess_known is False
    assert figures.account_type is None, "a string has no 0.0 to stand in"


def test_a_live_adapter_that_was_never_read_reported_room():
    adapter, _ = _adapter(BODY, live=True)
    figures = adapter.account_figures()          # health() never ran
    assert figures.buying_power == 0.0 and not figures.buying_power_known
    assert figures.maintenance_excess == 0.0 and not figures.maintenance_excess_known
    assert figures.read_at is None


def test_the_sandbox_row_maps_an_unknown_figure_to_none_not_zero():
    adapter, _ = _adapter({})
    adapter.health()
    figures = adapter.account_figures()
    assert figures.buying_power is None
    assert figures.maintenance_excess is None
    assert figures.account_type is None
    assert figures.read_at is None


def test_a_stale_venue_figure_was_trusted():
    limit = 2 * wb_mod._BALANCE_REFRESH_S
    assert wb_mod.ACCOUNT_FIGURES_MAX_AGE_S == limit == 600.0
    adapter, clock = _adapter(BODY)
    adapter.health()
    clock.advance(limit - 1)
    assert adapter.account_figures().buying_power == 4_000_000.0
    clock.advance(2)                       # 601 s: older than twice the refresh
    stale = adapter.account_figures()
    assert stale.buying_power is None and stale.buying_power_known is False
    assert stale.read_at is None, "an untrusted reading is not stamped as read"


def test_a_stale_live_figure_read_as_room():
    adapter, clock = _adapter(BODY, live=True)
    adapter.health()
    assert adapter.account_figures().buying_power == 4_000_000.0
    clock.advance(601)
    stale = adapter.account_figures()
    assert stale.buying_power == 0.0 and stale.buying_power_known is False


@pytest.mark.parametrize("raw", ["nan", "inf", "-inf", "abc", "", None, [], {}])
def test_an_unreadable_buying_power_became_a_number(raw):
    adapter, _ = _adapter({"total_cash_balance": "1.00", "day_buying_power": raw})
    adapter.health()
    figures = adapter.account_figures()
    assert figures.buying_power is None and not figures.buying_power_known


def test_a_failed_balance_read_left_the_old_figures_in_place():
    adapter, clock = _adapter(BODY)
    adapter.health()
    assert adapter.account_figures().buying_power_known
    clock.advance(wb_mod._BALANCE_REFRESH_S + 1)     # due for a re-read
    adapter._account_api.body = RuntimeError("404 not found")
    reading = adapter.health()
    assert reading.connected is True and reading.balance is None
    figures = adapter.account_figures()
    assert figures.buying_power is None and not figures.buying_power_known


def test_a_body_that_is_not_a_mapping_never_raises():
    adapter, _ = _adapter(["not", "a", "mapping"])
    adapter.health()
    assert adapter.account_figures().buying_power is None


def test_reading_the_account_figures_cost_a_second_request():
    """No new request: one balance call serves the display figure and every
    account figure, and ``account_figures()`` itself asks nobody."""
    adapter, clock = _adapter(BODY)
    accounts = adapter._account_api
    adapter.account_figures()
    assert accounts.calls == 0, "account_figures() must not touch the network"
    adapter.health()
    assert accounts.calls == 1
    adapter.account_figures()
    adapter.account_figures()
    clock.advance(10)
    adapter.health()                         # inside the refresh window
    assert accounts.calls == 1


def test_the_display_balance_is_unchanged_by_the_figures():
    adapter, _ = _adapter(BODY)
    reading = adapter.health()
    assert reading.balance == 1_000_000.0
    assert "4000000" not in reading.detail and "1000000" not in reading.detail


def test_a_margin_deficit_did_not_survive_the_reader(monkeypatch):
    """Field names for maintenance excess and account type are unobserved
    (design section 8), so the reader takes them from module tuples that are
    empty until the read-only probe names them. This proves the mechanism
    itself: a negative maintenance excess is a real deficit and is carried, a
    non-finite one is unknown."""
    monkeypatch.setattr(wb_mod, "_MAINTENANCE_EXCESS_FIELDS", ("probe_maint",))
    monkeypatch.setattr(wb_mod, "_ACCOUNT_TYPE_FIELDS", ("probe_type",))
    adapter, _ = _adapter({"probe_maint": "-125.50", "probe_type": " Cash "})
    adapter.health()
    figures = adapter.account_figures()
    assert figures.maintenance_excess == -125.5
    assert figures.maintenance_excess_known is True
    assert figures.account_type == "cash"

    adapter2, _ = _adapter({"probe_maint": "nan", "probe_type": ""}, live=True)
    adapter2.health()
    figures2 = adapter2.account_figures()
    assert figures2.maintenance_excess == 0.0
    assert figures2.maintenance_excess_known is False
    assert figures2.account_type is None


def test_no_maintenance_or_account_type_field_name_was_invented():
    """Unknown is not a guess: with no probe result, these read nothing."""
    assert wb_mod._MAINTENANCE_EXCESS_FIELDS == ()
    assert wb_mod._ACCOUNT_TYPE_FIELDS == ()


@pytest.mark.parametrize("bad", [math.nan, math.inf, -1.0, 5.0, 1, "0", True, [0.0]])
def test_a_bad_unknown_figure_was_accepted(bad):
    with pytest.raises(BrokerError):
        WebullBroker(app_key="k", app_secret="s", account_id="a",
                     unknown_figure=bad)


@pytest.mark.parametrize("ok", [None, 0.0, 0])
def test_the_two_unknown_figures_a_row_may_choose(ok):
    assert WebullBroker(app_key="k", app_secret="s", account_id="a",
                        unknown_figure=ok)._unknown_figure in (None, 0.0)


def test_a_live_adapter_built_as_the_docstring_says_reported_room():
    """The ``webull_live_credentials`` docstring says the live keywords are
    ``allowed_endpoints`` and ``venue_label`` -- nothing about the unknown
    figure. Built exactly that way, an unreported figure must still be 0.0:
    the coupling is the constructor's, not each caller's to remember."""
    from tbot.broker.webull import webull_live_credentials
    creds = webull_live_credentials({
        wb_mod.LIVE_APP_KEY_ENV: "k", wb_mod.LIVE_APP_SECRET_ENV: "s",
        wb_mod.LIVE_ACCOUNT_ID_ENV: "a"})
    adapter = WebullBroker(**creds, allowed_endpoints=LIVE_ENDPOINTS,
                           venue_label=LIVE_VENUE_LABEL)
    figures = adapter.account_figures()
    assert figures.buying_power == 0.0 and not figures.buying_power_known
    assert figures.maintenance_excess == 0.0
    assert not figures.maintenance_excess_known


def test_a_caller_chose_none_as_the_live_unknown_figure():
    """Even a caller that explicitly names the sandbox's ``None`` gets 0.0 on
    the live host."""
    adapter, _ = _adapter({}, live=True, unknown_figure=None)
    adapter.health()
    figures = adapter.account_figures()
    assert figures.buying_power == 0.0 and figures.maintenance_excess == 0.0


def test_a_reading_dated_in_the_future_was_trusted():
    """A wall clock stepped backwards after the read makes the reading's age
    negative. That is not 'fresh', it is unknowable: unknown, on both rows."""
    for live in (False, True):
        adapter, clock = _adapter(BODY, live=live)
        adapter.health()
        assert adapter.account_figures().buying_power == 4_000_000.0
        clock.wall -= dt.timedelta(seconds=5)          # the clock stepped back
        figures = adapter.account_figures()
        assert figures.buying_power_known is False, live
        assert figures.read_at is None, live
        assert figures.buying_power == (0.0 if live else None), live


def test_a_partial_reading_marked_the_unreported_figure_as_known(monkeypatch):
    """The ``*_known`` flags are per figure: a body that reports only buying
    power must say the maintenance excess was NOT reported (and vice versa),
    on both rows, so a refusal names the figure that was actually missing."""
    for live, unknown in ((False, None), (True, 0.0)):
        # buying power reported, maintenance excess not
        adapter, _ = _adapter(BODY, live=live)
        adapter.health()
        f = adapter.account_figures()
        assert f.buying_power == 4_000_000.0 and f.buying_power_known is True
        assert f.maintenance_excess == unknown
        assert f.maintenance_excess_known is False

        # maintenance excess reported, buying power not
        monkeypatch.setattr(wb_mod, "_MAINTENANCE_EXCESS_FIELDS", ("probe_maint",))
        adapter, _ = _adapter({"probe_maint": "-7.25"}, live=live)
        adapter.health()
        f = adapter.account_figures()
        assert f.maintenance_excess == -7.25 and f.maintenance_excess_known is True
        assert f.buying_power == unknown
        assert f.buying_power_known is False
        monkeypatch.undo()
