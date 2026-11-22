"""R17-EVERY-REPORT (21 Nov 2026): a ``long_term`` lot bought in the event lead is not sold at the
next cycle.

The question the operator answered at 19:46 ET said "(a) Renew the exception: `long_term` may trade
Mon 25 - Wed 27 Jan, selling the same day, before the report." R17 alone does not make that true.
``long_term_exits.decide`` has its own event flatten (rung 3): inside ``event_flatten_lead_days``
(3) calendar days of a Tesla earnings or deliveries date it sells ANY lot at the next cycle,
"regardless of profit or loss". A lot bought on the eve was bought and sold a minute later, for a
round trip of spread. So while the same-day allowance is on (the same-day sale ON and
``earnings_blackout_mode`` ``same_day``), a lot opened TODAY is not event-flattened: the same-day
sale (15:30 ET on the eve and the report day) sells it. A lot from an earlier day still is.

Guards (green before the change) say so in their docstrings; every other test fails on the code
before it.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.config import load_config
from tbot.data.events import TSLA_SCHEDULE
from tbot.market_calendar import ET, is_trading_day
from tbot.paper_trading.compute.long_term import (
    LongTermProfile,
    event_flatten_skips_same_day_lots_from_config,
    profile_from_config,
)
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.risk.exits import ExitReason
from tests.test_long_term_same_day import (
    CFG_ON,
    EXPIRY,
    PAID,
    PROFILE_ARGS,
    _engine_with_lot,
    _old_decide,
    _reason,
    at,
)

LEAD = dt.date(2026, 11, 20)            # the event: two calendar days after the DAY of `at()`


def _q4_days() -> tuple[dt.date, dt.date, dt.date, str]:
    """The eve, the report day, a far expiry and its OCC symbol, read from the Q4 2026 earnings row
    as the calendar holds it NOW (never typed: the January edit replaces the row in place, and
    ``test_the_tests_the_january_edit_turns_red...`` calls every test of a module that names the
    report with the edit planted)."""
    row = next(e for e in TSLA_SCHEDULE if e.name == "Q4 2026 earnings")
    report_day = row.when.astimezone(ET).date()
    eve = report_day - dt.timedelta(days=1)
    while not is_trading_day(eve):
        eve -= dt.timedelta(days=1)
    expiry = report_day + dt.timedelta(days=30)
    return eve, report_day, expiry, f"TSLA{expiry:%y%m%d}C00400000"


def _decide(config, *, now, opened_at, event=LEAD, bid=PAID, window=20.0, profile=None, sellable=...):
    prof = profile if profile is not None else profile_from_config(config)
    sell = bid if sellable is ... else sellable
    return lte.decide(now=now, entry_price=PAID, mark=bid, sellable=sell, opened_at=opened_at,
                      expiry=EXPIRY, config=config, next_event_date=event, printed_bid=sell,
                      quote_age_s=5.0, profile=prof, close_before_end_min=window)


def test_a_long_term_lot_bought_in_the_event_lead_was_sold_at_the_next_cycle():
    """The churn: a lot bought at 10:00, read at 10:05, two days before the event. Before the
    change ``decide`` answered ``long_term_event_flatten`` (a sale at the next cycle for a round
    trip of spread); now it holds, inside its target and stop band."""
    d = _decide(CFG_ON, now=at(10, 5), opened_at=at(10, 0))
    assert d.reason is ExitReason.HOLD, (d.reason, d.detail)
    assert "inside the target/stop band" in d.detail


def test_an_earlier_days_lot_inside_the_lead_lost_its_event_flatten():
    """Guard. A lot opened on an earlier Eastern day, inside the lead, is still flattened at the
    first fresh printed bid: the same-day promise is about a lot opened today."""
    d = _decide(CFG_ON, now=at(10, 5), opened_at=at(10, 0, day=dt.date(2026, 11, 17)))
    assert d.reason is lte.LongTermExitReason.EVENT_FLATTEN, (d.reason, d.detail)


def test_the_exemption_survived_the_rollback_row():
    """``earnings_blackout_mode`` ``full`` (the rollback row of R17) takes the exemption away with
    it, so ONE row restores today's behaviour: ``decide`` is the old function on a grid of times,
    fill times, bids and leads, and a same-day lot is flattened again."""
    config = {**CFG_ON, "earnings_blackout_mode": "full"}
    prof = profile_from_config(config)
    assert prof.event_flatten_skips_same_day_lots is False
    d = _decide(config, now=at(10, 5), opened_at=at(10, 0))
    assert d.reason is lte.LongTermExitReason.EVENT_FLATTEN
    off = dataclasses.replace(profile_from_config(CFG_ON), event_flatten_skips_same_day_lots=False)
    on = profile_from_config(CFG_ON)
    assert on.event_flatten_skips_same_day_lots is True
    seen = 0
    for now in (at(9, 31), at(10, 5), at(15, 25), at(15, 35), at(10, 5, day=dt.date(2026, 11, 19))):
        for opened in (None, at(10, 0), at(10, 0, day=dt.date(2026, 11, 17))):
            for bid in (PAID, PAID * 1.2, PAID * 0.7):
                for event in (None, LEAD, dt.date(2026, 11, 18), dt.date(2026, 11, 25)):
                    a = _decide(config, now=now, opened_at=opened, event=event, bid=bid, profile=prof)
                    b = _decide(config, now=now, opened_at=opened, event=event, bid=bid, profile=off)
                    assert (a.reason, a.urgency, a.detail) == (b.reason, b.urgency, b.detail), (
                        now, opened, bid, event)
                    seen += 1
    assert seen == 5 * 3 * 3 * 4


def test_the_exemption_survived_same_day_off():
    """``long_term_same_day_only`` false (the overnight rollback of 18 Nov): the lot may be carried,
    so the event flatten stays whole, for a lot opened today as for any other. Also the OFF
    differential against the pre-18-Nov function."""
    config = {**CFG_ON, "long_term_same_day_only": False}
    prof = profile_from_config(config)
    assert prof.event_flatten_skips_same_day_lots is False
    d = _decide(config, now=at(10, 5), opened_at=at(10, 0))
    assert d.reason is lte.LongTermExitReason.EVENT_FLATTEN
    for now in (at(9, 31), at(10, 5), at(15, 35)):
        for opened in (at(10, 0), at(10, 0, day=dt.date(2026, 11, 17))):
            for event in (None, LEAD, dt.date(2026, 11, 18)):
                new = _decide(config, now=now, opened_at=opened, event=event, profile=prof)
                reason, urgency, detail = _old_decide(
                    now=now, entry_price=PAID, mark=PAID, sellable=PAID, opened_at=opened,
                    expiry=EXPIRY, next_event_date=event, printed_bid=PAID, quote_age_s=5.0, prof=prof)
                assert (new.reason, new.urgency, new.detail) == (reason, urgency, detail), (
                    now, opened, event)


@pytest.mark.parametrize("config", [
    pytest.param(load_config(env={"TBOT_PROFILE": "prod"}), id="prod through the loader"),
    pytest.param(load_config(env={"TBOT_PROFILE": "prod", "TBOT_EARNINGS_BLACKOUT_MODE": "same_day"}),
                 id="prod asked for same_day"),
    pytest.param({k: v for k, v in CFG_ON.items() if k != "profile"}, id="a configuration naming no profile"),
    pytest.param({**CFG_ON, "earnings_blackout_mode": "Same_Day"}, id="a mode spelt another way"),
    pytest.param({**CFG_ON, "earnings_blackout_mode": True}, id="a mode that is not text"),
])
def test_the_prod_profile_kept_the_event_flatten_exemption(config):
    """The exemption is paper only: anything that is not the exact paper profile with the exact
    word ``same_day`` keeps the event flatten (unknown is not permission)."""
    prof = profile_from_config({**config, "long_term_same_day_only": True})
    assert prof.event_flatten_skips_same_day_lots is False
    d = _decide({**config, "long_term_same_day_only": True}, now=at(10, 5), opened_at=at(10, 0), profile=prof)
    assert d.reason is lte.LongTermExitReason.EVENT_FLATTEN


def test_a_hand_built_profile_exempted_a_lot_from_the_event_flatten():
    """Guard. A profile built directly (a test, a replay's hand-made value) is the old rule: the
    field defaults to False, as ``same_day_only`` does."""
    prof = LongTermProfile(**PROFILE_ARGS, same_day_only=True)
    assert prof.event_flatten_skips_same_day_lots is False
    d = _decide(CFG_ON, now=at(10, 5), opened_at=at(10, 0), profile=prof)
    assert d.reason is lte.LongTermExitReason.EVENT_FLATTEN


def test_a_lot_with_no_fill_time_was_called_opened_today():
    """An unknown fill time is not "today": the old flatten applies."""
    d = _decide(CFG_ON, now=at(10, 5), opened_at=None)
    assert d.reason is lte.LongTermExitReason.EVENT_FLATTEN


def test_a_same_day_lot_was_called_an_earlier_day_on_the_utc_clock():
    """A lot opened at 15:00 ET (20:00 UTC) and read at 19:30 ET, which is 00:30 UTC of the NEXT
    UTC date. By the market's date it is the same day (section 1: the market's date is Eastern)."""
    opened = at(15, 0)
    now = dt.datetime(2026, 11, 19, 0, 30, tzinfo=dt.UTC)
    assert now.astimezone(ET).date() == opened.astimezone(ET).date()
    d = _decide(CFG_ON, now=now, opened_at=opened, window=30.0)
    assert d.reason is ExitReason.HOLD, (d.reason, d.detail)


def test_a_late_fill_was_dated_by_its_utc_day():
    """A lot filled at 20:00 ET (01:00 UTC of the NEXT UTC date) and read at 20:30 ET is a lot of
    one Eastern day. The exemption compares Eastern dates on both sides; a fill read on the UTC
    date would call it an earlier day and flatten it. (Real option fills come before 19:00 ET:
    this is the case that tells the two clocks apart.)"""
    opened, now = at(20, 0), at(20, 30)
    assert opened.astimezone(dt.UTC).date() != now.astimezone(ET).date()
    d = _decide(CFG_ON, now=now, opened_at=opened, window=30.0)
    assert d.reason is ExitReason.HOLD, (d.reason, d.detail)


def test_a_profile_with_the_same_day_sale_off_exempted_a_lot():
    """The exemption is "the same-day sale sells it today", so it needs the same-day sale ON in the
    profile ``decide`` is handed, not only when ``profile_from_config`` built it. A profile with the
    field true and ``same_day_only`` false (the loop builds that for an overnight rule) is
    flattened as before: nothing would sell that lot today."""
    on = profile_from_config(CFG_ON)
    assert on.event_flatten_skips_same_day_lots is True and on.same_day_only is True
    mixed = dataclasses.replace(on, same_day_only=False)
    d = _decide(CFG_ON, now=at(10, 5), opened_at=at(10, 0), profile=mixed)
    assert d.reason is lte.LongTermExitReason.EVENT_FLATTEN, (d.reason, d.detail)


@pytest.mark.parametrize("name", ["long_term@overnight", "long_term@trendhold"])
def test_an_overnight_rule_held_a_lot_through_the_report_in_the_replay(name, tmp_path):
    """The nightly loop's replay builds its profile from the frozen PAPER configuration (the
    exemption on) and then sets ``same_day_only`` from the rule's own exit block
    (``interpret.long_term_profile_for``): an overnight rule is "same-day sale OFF, exemption ON".
    Without the check above, the control rule ``long_term@overnight`` ("the rule paper ran until 18
    Nov 2026") and ``long_term@trendhold`` held a lot bought on the report day through the report,
    where the event flatten sold it at the first fresh bid. Read through the real seed rules and
    the real ``plan_for``, on the report day of the Q4 row."""
    import json
    import pathlib

    from tbot.shadow_learning.rules import interpret
    from tbot.shadow_learning.rules import schema as sc
    from tests._rule_loop_support import frozen_for_tests, real_dead_families

    frozen = frozen_for_tests(tmp_path, {"long_term_same_day_only": True})
    seed = pathlib.Path(__file__).resolve().parents[1] / "rules" / "seed" / f"{name}.json"
    rule = sc.validate_rule(json.loads(seed.read_text()), frozen=frozen,
                            dead_families=real_dead_families())
    assert isinstance(rule, sc.Rule), getattr(rule, "reason", "")
    plan = interpret.plan_for(rule)
    assert isinstance(plan, interpret.Plan), plan
    profile = interpret.long_term_profile_for(plan)
    assert profile.same_day_only is False, "an overnight rule: the same-day sale is off"
    assert profile.event_flatten_skips_same_day_lots is True, (
        "the premise: the frozen paper configuration gives the exemption, the rule gives the "
        "overnight exit")
    _eve, report_day, far_expiry, _occ = _q4_days()
    opened = at(10, 0, day=report_day)
    for hh, mm in ((10, 5), (15, 35), (15, 59)):
        d = lte.decide(now=at(hh, mm, day=report_day), entry_price=PAID, mark=PAID, sellable=PAID,
                       opened_at=opened, expiry=far_expiry, config=frozen, next_event_date=report_day,
                       printed_bid=PAID, quote_age_s=5.0, profile=profile, close_before_end_min=None)
        assert d.reason is lte.LongTermExitReason.EVENT_FLATTEN, (name, hh, mm, d.reason, d.detail)


def test_the_exemption_hid_the_target_or_the_stop():
    """Guard for the rungs after the one that moved: a same-day lot inside the lead still sells at
    its target and at its stop, off a fresh printed bid, under their own labels."""
    up = _decide(CFG_ON, now=at(10, 5), opened_at=at(10, 0), bid=PAID * 1.2)
    down = _decide(CFG_ON, now=at(10, 5), opened_at=at(10, 0), bid=PAID * 0.7)
    assert up.reason is lte.LongTermExitReason.TARGET, (up.reason, up.detail)
    assert down.reason is lte.LongTermExitReason.STOP, (down.reason, down.detail)


def test_a_same_day_lot_in_the_lead_was_not_sold_at_the_release_flatten():
    """Inside the lead the same-day sale is what sells the lot, at the release-aware flatten: a
    30-minute window on the eve and the report day (15:30 ET), not 15:40."""
    for (hh, mm), want in (((15, 35), lte.LongTermExitReason.SESSION_END), ((15, 25), ExitReason.HOLD)):
        d = _decide(CFG_ON, now=at(hh, mm), opened_at=at(10, 0), window=30.0)
        assert d.reason is want, (hh, mm, d.reason, d.detail)


def test_a_same_day_lot_with_no_fresh_bid_at_the_flatten_was_not_held_and_said_so():
    """No fresh printed bid at the flatten: HOLD, said in the cycle record, asked again every
    cycle (a stale or modelled price is never a fill). The wording is the same-day rung's own."""
    d = _decide(CFG_ON, now=at(15, 35), opened_at=at(10, 0), window=30.0, bid=PAID, sellable=None)
    assert d.reason is ExitReason.HOLD
    assert "same-day sale due" in d.detail and "no fresh printed bid" in d.detail, d.detail


def test_a_fault_in_the_exemption_skipped_the_flatten():
    """Guard. A fill time that raises when read cannot take the old flatten away or raise out of
    ``decide`` (the engine's per-lot ``try`` would skip the lot's whole exit check)."""
    class Broken(dt.datetime):
        def astimezone(self, tz=None):          # the Eastern date cannot be read
            raise RuntimeError("calendar fault")

    opened = Broken(2026, 11, 18, 10, 0, tzinfo=ET)
    d = _decide(CFG_ON, now=at(10, 5), opened_at=opened)
    assert d.reason is lte.LongTermExitReason.EVENT_FLATTEN


def test_a_fault_reading_the_mode_exempted_a_lot():
    """The verifier's survivor V10. When the R17 mode cannot be read (a settings mapping that raises on
    that key), the reader answers False, never True: unknown is not permission. The lot opened today
    then keeps the old event flatten, as a prod profile does. A fault that granted the exemption would
    hold a lot through a report on a settings fault."""
    class ModeFault(dict):
        def __getitem__(self, key):
            if key == "earnings_blackout_mode":
                raise RuntimeError("settings fault")
            return super().__getitem__(key)

    config = ModeFault(CFG_ON)
    assert event_flatten_skips_same_day_lots_from_config(config) is False
    assert profile_from_config(config).event_flatten_skips_same_day_lots is False
    d = _decide(config, now=at(10, 5), opened_at=at(10, 0))
    assert d.reason is lte.LongTermExitReason.EVENT_FLATTEN, (d.reason, d.detail)
    # the same lot under the readable configuration is held, so the fault is what changed the answer
    assert _decide(CFG_ON, now=at(10, 5), opened_at=at(10, 0)).reason is ExitReason.HOLD


def test_the_profile_field_was_read_from_the_wrong_keys():
    """The field is true only for the exact paper profile, the exact word ``same_day`` and the
    same-day sale ON; every other reading is false."""
    for extra, want in (({}, True),
                        ({"earnings_blackout_mode": "full"}, False),
                        ({"long_term_same_day_only": False}, False),
                        ({"profile": "prod"}, False),
                        ({"earnings_blackout_mode": None}, False)):
        got = profile_from_config({**CFG_ON, **extra}).event_flatten_skips_same_day_lots
        assert got is want, (extra, got)


# ------------------------------------------------------------------- through the engine
def test_a_long_term_lot_opened_on_the_report_eve_was_flat_by_the_flatten():
    """Whole flow through ``Engine.tick`` with the shipped calendar. Tue 26 Jan 2027 is two days
    before the Q4 2026 report (an unconfirmed guess of Wed 27 Jan 16:05 ET). A lot bought at 10:00
    is held through the morning (before the change the next cycle sold it, as
    ``long_term_event_flatten``) and sold by the same-day sale at 15:30 ET, 30 minutes before the
    close, the release-aware window."""
    eve, _report_day, expiry, occ = _q4_days()
    for (hh, mm), want_reason, flat in (((10, 1), "hold", False), ((15, 29), "hold", False),
                                        ((15, 30), "long_term_session_end", True)):
        now = at(hh, mm, day=eve)
        eng, pf = _engine_with_lot(now, opened=at(10, 0, day=eve), expiry=expiry, occ=occ)
        eng.tick(now)
        assert _reason(eng, occ) == want_reason, (hh, mm, _reason(eng, occ))
        assert bool(pf.open_positions) is (not flat), (hh, mm)


def test_a_long_term_lot_opened_at_13_59_on_the_report_day_was_open_after_the_flatten():
    """The report day itself: a lot bought at 13:59 (the last minute before the cut-off) is held
    until the flatten at 15:30 and then sold, so it is flat 35 minutes before the report. Before
    the change the first cycle sold it."""
    _eve, report_day, expiry, occ = _q4_days()
    opened = at(13, 59, day=report_day)
    for (hh, mm), want_reason, flat in (((14, 0), "hold", False), ((15, 29), "hold", False),
                                        ((15, 30), "long_term_session_end", True)):
        now = at(hh, mm, day=report_day)
        eng, pf = _engine_with_lot(now, opened=opened, expiry=expiry, occ=occ)
        eng.tick(now)
        assert _reason(eng, occ) == want_reason, (hh, mm, _reason(eng, occ))
        assert bool(pf.open_positions) is (not flat), (hh, mm)


def test_a_lot_carried_from_the_eve_to_the_report_day_lost_its_event_flatten():
    """Guard. A lot opened on the eve and still open on the report day is NOT exempt: it opened an
    earlier day, so the event flatten sells it at the first fresh printed bid of the report day."""
    eve, report_day, expiry, occ = _q4_days()
    now = at(9, 31, day=report_day)
    eng, pf = _engine_with_lot(now, opened=at(15, 0, day=eve), expiry=expiry, occ=occ)
    eng.tick(now)
    assert _reason(eng, occ) in ("long_term_event_flatten", "long_term_session_end")
    assert not pf.open_positions


def test_the_long_term_boot_line_said_the_event_flatten_covers_a_lot_opened_today():
    """The boot line named "the 3-day event flatten" as a backstop with no word about the lot
    opened today, which the allowance now exempts. The prefix a validator matches stays."""
    from tbot.learning.long_term_same_day_boot import report_long_term_same_day

    on = report_long_term_same_day(CFG_ON, dict(CFG_ON), {}, {})
    assert on and on[0].startswith("long_term: same-day sale ON.")
    assert "opened today" in on[0], on[0]
    assert "earlier day" in on[0]
    off = report_long_term_same_day({**CFG_ON, "long_term_same_day_only": False},
                                    dict(CFG_ON), {}, {})
    assert off[0].startswith("long_term: overnight carry ON")
