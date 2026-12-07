"""LONG-TERM-FIRST-ENTRY (27 Nov 2026, the build of the two Monday rules): R23, no ``long_term`` buy in the first 20 minutes after the
exchange calendar's open. Every test is named after the mistake it prevents.

The rule is a risk rule (the last of ``RULES``, after R22) and not a ``continue`` in the entry loop and not a later
``DIRECTION_FIRST_ENTRY_MIN``: only a risk refusal leaves the record the evening table needs (the candidate's
``long_term_prediction`` row with ``risk_allowed`` 0 and ``refusing_rule`` holding ``R23``, and a refusal row with R23's own words).
The key is ``long_term_first_entry_min`` (float, 1.0 to 60.0, paper default 20.0, rollback row 1.0, no prod pin).
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import logging
import math
import pathlib
from types import SimpleNamespace

import pytest

import tbot.config as config
import tbot.risk.rules as rules
from tbot.app import Application
from tbot.broker.simulator import SimulatedBroker
from tbot.config import DEFAULTS, ENV_RANGES, LONG_TERM_RANGES, load_config, standing_rollback_rows
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.learning.shadow import record_forward_cycle
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.paper_trading.compute import long_term as lt
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import LONG_TERM, RULES, evaluate
from tbot.storage.config_table import BOUNDS, validate_overlay
from tbot.storage.db import connect, migrate
from tests._order_sites import assert_order_sites
from tests.test_risk_rules import ctx, quote

KEY = "long_term_first_entry_min"
DAY = dt.date(2026, 9, 3)                                   # a Thursday, a full session
SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"


def at(hour: int, minute: int, second: int = 0, micro: int = 0, day: dt.date = DAY) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour, minute, second, micro, tzinfo=ET)


def _candidate(*, strategy: str | None = LONG_TERM, side: Side = Side.BUY, now: dt.datetime | None = None) -> OrderIntent:
    q = quote(occ_symbol="TSLA260925C00440000", expiry=dt.date(2026, 9, 25), strike=440.0, bid=4.90, ask=5.00, last=4.95,
              delta=0.35, open_interest=500)
    meta = None if strategy is None else {"strategy": strategy}
    return OrderIntent(legs=[Leg(quote=q, side=side)], quantity=1, limit_price=5.00, submitted_at=now or at(11, 0),
                       profit_target=75.0, quote_age_s=10.0, underlying_age_s=5.0, meta=meta)


def _r23(intent: OrderIntent, now: dt.datetime, **cfg):
    return rules.r23_long_term_first_entry(intent, ctx(now=now, asof=now.astimezone(ET).date(), config={**load_config(env={}), **cfg}))


# ------------------------------------------------------------------------------------------ the rule in the live list
def test_r23_was_declared_and_never_evaluated():
    """R23 is the last rule of the live list, right after R22: a rule that is written and not in `RULES` refuses nothing."""
    names = [f.__name__ for f in RULES]
    assert "r23_long_term_first_entry" in names, "R23 is declared but never evaluated"
    assert names.index("r23_long_term_first_entry") == names.index("r22_long_term_one_side") + 1
    assert names.index("r23_long_term_first_entry") == len(names) - 1


def test_a_long_term_buy_was_made_in_the_first_20_minutes_through_the_rule_list():
    """The whole list, as the engine runs it: at 09:31 the candidate is refused by R23 and by R23 alone; at 09:50:00 R23 passes it."""
    early = evaluate(_candidate(now=at(9, 31)), ctx(now=at(9, 31), asof=DAY, config=load_config(env={})))
    assert "R23" in early.reason_codes, early
    on_time = evaluate(_candidate(now=at(9, 50)), ctx(now=at(9, 50), asof=DAY, config=load_config(env={})))
    assert "R23" not in on_time.reason_codes, on_time


@pytest.mark.parametrize("now, refused", [
    (at(9, 49, 59, 999_999), True), (at(9, 50, 0, 0), False), (at(9, 50, 1, 0), False), (at(9, 31), True), (at(9, 49), True)])
def test_a_buy_at_exactly_0950_was_refused(now, refused):
    """The edge is strict: 09:49:59.999999 is refused, 09:50:00.000 is allowed. Eastern 09:30 plus 20.0 minutes."""
    verdict = _r23(_candidate(now=now), now)
    assert verdict.passed is (not refused), (now, verdict)
    assert verdict.rule == "R23"


def test_the_refusal_says_long_term_and_names_the_key_and_the_hour():
    """The blockers panel needs "long-term" in the words (`_refusal_names_long_term`); the log cuts a detail at 400 characters."""
    verdict = _r23(_candidate(now=at(9, 40)), at(9, 40))
    assert not verdict.passed
    text = verdict.detail.lower()
    assert "long-term" in text and KEY in verdict.detail and "09:50" in verdict.detail, verdict.detail
    assert len(verdict.detail) < 400


def test_a_refusal_text_did_not_follow_the_minutes():
    """The hour in the words is the calendar's open plus the key, not a typed 09:50: at 30 minutes it says 10:00 and at 1.0 nothing is refused."""
    verdict = _r23(_candidate(now=at(9, 40)), at(9, 40), **{KEY: 30.0})
    assert not verdict.passed and "10:00" in verdict.detail, verdict.detail
    assert _r23(_candidate(now=at(9, 31)), at(9, 31), **{KEY: 1.0}).passed, "1.0 is the rollback row: nothing is refused from 09:31"
    assert _r23(_candidate(now=at(10, 0)), at(10, 0), **{KEY: 30.0}).passed


# ------------------------------------------------------------------------------------------ the day and the open
def test_the_first_buy_cut_read_the_utc_date():
    """At 23:30 Eastern on Mon 30 Nov 2026 the UTC date is already Tue 1 Dec. The open is the Eastern day's: the buy is not before it."""
    now = dt.datetime(2026, 11, 30, 23, 30, tzinfo=ET)
    assert now.astimezone(dt.UTC).date() == dt.date(2026, 12, 1)
    verdict = _r23(_candidate(now=now), now)
    assert verdict.passed, verdict


def test_the_first_buy_cut_used_a_typed_0930(monkeypatch):
    """The open comes from the exchange calendar, never a typed 09:30: a calendar that opens at 10:00 puts the first buy at 10:20."""
    real = rules.session_for
    shifted = SimpleNamespace(open=at(10, 0), close=at(16, 0))
    monkeypatch.setattr(rules, "session_for", lambda day: shifted if day == DAY else real(day))
    assert not _r23(_candidate(now=at(10, 10)), at(10, 10)).passed
    assert _r23(_candidate(now=at(10, 20)), at(10, 20)).passed


@pytest.mark.parametrize("day", [dt.date(2026, 11, 27), dt.date(2026, 12, 24)])
def test_a_half_day_moved_the_first_buy_cut(day):
    """A 13:00 close opens at 09:30 like any day: the first buy is 09:50 on a half day too (the cut is after the open, not before the close)."""
    assert not _r23(_candidate(now=at(9, 49, day=day)), at(9, 49, day=day)).passed
    assert _r23(_candidate(now=at(9, 50, day=day)), at(9, 50, day=day)).passed


def test_a_closed_day_was_refused_by_r23_instead_of_r13():
    """A weekend or a holiday has no session: R13 refuses there, and R23 does not add a second reason (the exit of the rule is `ok`)."""
    sunday = dt.date(2026, 11, 29)
    assert _r23(_candidate(now=at(9, 40, day=sunday)), at(9, 40, day=sunday)).passed
    thanksgiving = dt.date(2026, 11, 26)
    assert _r23(_candidate(now=at(9, 40, day=thanksgiving)), at(9, 40, day=thanksgiving)).passed


def test_a_calendar_fault_let_an_early_buy_through(monkeypatch):
    """Unknown restrains: a calendar that raises refuses the buy, with words that say the calendar could not be read. It never raises."""
    def broken(_day):
        raise RuntimeError("calendar down")

    monkeypatch.setattr(rules, "session_for", broken)
    verdict = _r23(_candidate(now=at(9, 40)), at(9, 40))
    assert not verdict.passed and "calendar" in verdict.detail.lower() and "long-term" in verdict.detail.lower(), verdict


def test_a_naive_cycle_clock_was_read_as_a_zone():
    """Section 1: a naive time is an error, never a default to local time. The rule refuses it with words and never raises."""
    naive = dt.datetime(2026, 9, 3, 11, 0)
    verdict = _r23(_candidate(now=naive), naive)
    assert not verdict.passed and verdict.rule == "R23", verdict
    # 27 Nov 2026 (RL mutant run): comparing a naive clock with the aware open raises a TypeError that the same guard would also turn into a refusal, so the
    # pass/fail alone cannot tell the explicit check from its absence; the words can (the contract is "not timezone-aware", a ValueError).
    assert "ValueError" in verdict.detail, verdict.detail


# ------------------------------------------------------------------------------------------ who it judges
@pytest.mark.parametrize("strategy", [None, "opening_drive", "macd_rsi", "signal_desk"])
def test_the_first_buy_cut_refused_another_strategy(strategy):
    """A no-op for every intent that is not `long_term`'s own: the shape of R20, R21 and R22."""
    assert _r23(_candidate(strategy=strategy, now=at(9, 40)), at(9, 40)).passed, strategy


def test_the_first_buy_cut_refused_an_exit():
    """A SELL is an exit and is never refused here, whatever the clock says."""
    assert _r23(_candidate(side=Side.SELL, now=at(9, 40)), at(9, 40)).passed


def test_a_legless_intent_raised_out_of_r23():
    """A raise out of a rule ends the whole entry loop for the cycle: a legless `long_term` intent passes R23 and raises nothing."""
    legless = dataclasses.replace(_candidate(now=at(9, 40)), legs=[])
    assert _r23(legless, at(9, 40)).passed


# ------------------------------------------------------------------------------------------ what the key may hold
class _Frozen(dict):
    """A configuration that RAISES on `.get` and `[]` for a key it does not hold, as the rule loop's `FrozenConfig` does."""

    def __getitem__(self, key):
        if key not in self:
            raise LookupError(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        return self[key]


def test_a_frozen_rule_without_the_key_was_refused_by_r23():
    """A rule registered before the key existed has no such key: it means off (a replay places no live entry), asked with `in` first."""
    frozen = _Frozen({k: v for k, v in load_config(env={}).items() if k != KEY})
    assert KEY not in frozen
    verdict = rules.r23_long_term_first_entry(_candidate(now=at(9, 40)), ctx(now=at(9, 40), asof=DAY, config=frozen))
    assert verdict.passed and "not enforced" in verdict.detail, verdict


def test_a_hand_built_mapping_without_the_key_was_refused_by_r23(caplog):
    """RL mutant run (27 Nov 2026): a plain mapping that lacks the key (a test, a replay's hand-made config) is R23 OFF, not the shipped 20.0 with an ERROR:
    `in` is asked first, so a missing key is told apart from a key that holds `None`."""
    rules._FIRST_ENTRY_REPORTED.clear()
    plain = {k: v for k, v in load_config(env={}).items() if k != KEY}
    with caplog.at_level(logging.ERROR, logger="tbot.risk.rules"):
        verdict = rules.r23_long_term_first_entry(_candidate(now=at(9, 40)), ctx(now=at(9, 40), asof=DAY, config=plain))
    assert verdict.passed and "not enforced" in verdict.detail, verdict
    assert not caplog.records, "a missing key is not a bad value: no ERROR line"


@pytest.mark.parametrize("bad", [True, False, "20", None, math.nan, math.inf, -5.0, 0.5, 61.0, 1000])
def test_a_bad_first_buy_value_switched_the_cut_off(bad, caplog):
    """A value that is not a number from 1.0 to 60.0 reads as the SHIPPED 20.0 (a restraint: unknown restrains), said once at ERROR."""
    rules._FIRST_ENTRY_REPORTED.clear()
    with caplog.at_level(logging.ERROR, logger="tbot.risk.rules"):
        early = _r23(_candidate(now=at(9, 40)), at(9, 40), **{KEY: bad})
        late = _r23(_candidate(now=at(9, 55)), at(9, 55), **{KEY: bad})
    assert not early.passed and late.passed, (bad, early, late)
    errors = [r for r in caplog.records if KEY in r.getMessage()]
    assert len(errors) == 1, [r.getMessage() for r in caplog.records]
    rules._FIRST_ENTRY_REPORTED.clear()


def test_the_shipped_default_and_the_reader_default_were_two_numbers():
    """The rule's own copy of the shipped minutes equals the key's default, and the bounds are one range in four places."""
    assert DEFAULTS[KEY] == 20.0 and isinstance(DEFAULTS[KEY], float)
    assert DEFAULTS[KEY] == rules.LONG_TERM_FIRST_ENTRY_DEFAULT_MIN
    assert rules.LONG_TERM_FIRST_ENTRY_KEY == KEY
    assert LONG_TERM_RANGES[KEY] == (1.0, 60.0) == BOUNDS[KEY] == lt._RANGES[KEY]
    assert ENV_RANGES[KEY] == (1.0, 60.0)


def test_the_first_buy_key_differed_between_the_three_doors():
    """The settings table, the environment and the reader refuse the same values."""
    base = load_config(env={})
    for good in (1.0, 1, 20, 20.5, 60.0):
        accepted, complaints = validate_overlay({KEY: good}, dict(base))
        assert accepted == {KEY: float(good)} and not complaints, (good, complaints)
    for bad in (0.99, 61, -1, True, False, "20", None, math.nan, math.inf):
        accepted, _ = validate_overlay({KEY: bad}, dict(base))
        assert KEY not in accepted, bad
    assert load_config(env={"TBOT_LONG_TERM_FIRST_ENTRY_MIN": "30"})[KEY] == 30.0
    assert load_config(env={"TBOT_LONG_TERM_FIRST_ENTRY_MIN": "61"})[KEY] == 20.0, "a line outside the range is refused: the default is used"


def test_the_first_buy_rollback_row_was_deleted_by_a_bare_apply():
    """The way back is one row to SET: `long_term_first_entry_min` 1.0. The built-in default (20.0) is the decision, so a bare `--apply` would
    delete the 1.0 row and re-seed 20.0 under the rollback: `standing_rollback_rows` keeps it. A row at any other value is not a rollback."""
    assert config.LONG_TERM_FIRST_ENTRY_ROLLBACK == {KEY: 1.0}
    assert "LONG_TERM_FIRST_ENTRY_ROLLBACK" in config.__all__
    kept = standing_rollback_rows(DEFAULTS, {KEY: 1.0})
    assert KEY in kept, kept
    assert KEY not in standing_rollback_rows(DEFAULTS, {KEY: 30.0}), "a row at 30 is the operator's own value, not the rollback"
    assert KEY not in standing_rollback_rows(DEFAULTS, {KEY: True}), "a bool is not the number 1.0"


def test_the_first_buy_key_gained_a_pin_the_entry_says_it_does_not_have():
    """Not locked to paper in code, said plainly in the entry: `long_term` is pinned off on prod and the rule only refuses. No pin dictionary names the key."""
    for name in dir(config):
        value = getattr(config, name)
        if name.endswith("_PINNED") and isinstance(value, dict):
            assert KEY not in value, name
    assert KEY not in config.PROD_PINNED and KEY not in config.PROD_CEILINGS


def test_the_first_buy_key_became_tunable():
    """The 20 minutes was picked after the data was seen (a forking path): no review, tuner or council may step it."""
    from tbot.learning import tier_promotion
    from tbot.research import rule_review

    tunable = {key for keys in tier_promotion.TUNABLE_KEYS.values() for key in keys}
    assert KEY not in tunable
    assert KEY not in set(rule_review.PAPER_PROPOSAL_KEYS)


def test_the_first_buy_key_was_offered_on_the_switches_page():
    """A number is not a switch: the Switches page lists boolean keys only, so no description is required for it."""
    from tbot.web import api

    assert KEY not in set(getattr(api, "_SWITCH_WHAT", {}))


# ------------------------------------------------------------------------------------------ the direction is not touched
def test_the_first_buy_cut_changed_the_direction_window():
    """`DIRECTION_FIRST_ENTRY_MIN` stays 1.0: the direction is still read from 09:31, and the candidate at 09:50 is the candidate the bot
    makes today at 09:50. Option A of the brief (a later direction window) was rejected because it leaves no record of a refused buy."""
    assert lt.DIRECTION_FIRST_ENTRY_MIN == 1.0


# ------------------------------------------------------------------------------------------ through the real engine
def _engine_at(now: dt.datetime, *, cfg: dict | None = None, entry_reads=None) -> tuple[Engine, OrderIntent]:
    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.register("news", expected_gap_s=1080)
    for name in reg.sources:
        reg.get(name).record_success(now.astimezone(dt.UTC), content_ts=now.astimezone(dt.UTC))
    ladder = CapabilityLadder(reg)
    ladder.evaluate(now, market_open=True)
    ladder.evaluate(now, market_open=True)
    candidate = _candidate(now=now)
    snap = ChainSnapshot(source="cboe", snapshot_ts=now, ingest_ts=now, spot=372.80, quotes=[candidate.legs[0].quote])
    config_ = {**load_config(env={}), "capital": 10_000.0, "max_cost_per_contract": 0, "daily_trading_budget": 0,
               "max_trades_per_day": 0, "long_term_max_fires_per_day": 10, "long_term_capital_dollars": 2000.0,
               "max_total_exposure_fraction": 0.95, "max_concurrent_positions": 10, **(cfg or {})}
    pf = Portfolio(starting_cash=10_000.0)
    engine = Engine(ladder=ladder, portfolio=pf, broker=SimulatedBroker(clock=now), config=config_, fetch_news=lambda _n: [],
                    fetch_chain=lambda _n: snap, propose=lambda *_: [candidate], exit_rules=ExitRules(), dry_run=False,
                    marks=lambda: {}, long_term_lot=lambda pos: LongTermLog(path=None).lot_side(pos) is not None)
    engine.entry_reads = entry_reads
    return engine, candidate


def _entries(result) -> list:
    return [o for o in result.orders if not (o.intent.meta or {}).get("exit")]


def test_a_long_term_buy_was_made_in_the_first_20_minutes():
    """Through a real `Engine.tick`: the 09:40 candidate is refused by R23 (and is the only rule that refuses it), nothing is sent; the SAME
    candidate at 09:50:00 fills. This is the mistake: five buys decided before 09:50 on 19, 23, 24, 25 and 27 Nov lost $560.66 (4 stops, 1 target)."""
    engine, _ = _engine_at(at(9, 40))
    early = engine.tick(at(9, 40))
    assert not _entries(early), "a long_term buy was made at 09:40"
    refused = [d for d in early.decisions if not d.allowed]
    assert refused and all(d.reason_codes == ["R23"] for d in refused), [d.reason_codes for d in early.decisions]
    engine, _ = _engine_at(at(9, 50))
    on_time = engine.tick(at(9, 50))
    assert _entries(on_time), f"the control did not fill at 09:50:00: {on_time.errors}; {[d.reason_codes for d in on_time.decisions]}"


def test_the_rollback_row_at_1_0_refused_an_early_buy_through_the_engine():
    """With the key at 1.0 (the rollback row) the early candidate passes R23 and fills at 09:40: the rule is exactly today's."""
    engine, _ = _engine_at(at(9, 40), cfg={KEY: 1.0})
    result = engine.tick(at(9, 40))
    assert _entries(result), f"{result.errors}; {[d.reason_codes for d in result.decisions]}"


def test_a_refused_early_buy_left_no_prediction_row_and_no_refusal_words(tmp_path):
    """The record: the refused candidate stays in `priced_candidates` with its decision, so the existing writers record it. The
    `long_term_prediction` row has `risk_allowed` 0 and `refusing_rule` holding R23 (the evening table's 09:31 arm reads the rows refused
    ONLY by R23), and the refusal ledger holds one row with `rule_code` R23, R23's own words and the contract."""
    now = at(9, 40)
    engine, _candidate = _engine_at(now)
    result = engine.tick(now)
    assert result.priced_candidates, "the refused candidate was dropped before priced_candidates: no row can be written"
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    written = record_forward_cycle(conn, result, config=dict(engine.config), spot=372.80, spot_source="test")
    assert written >= 1
    row = conn.execute("SELECT risk_allowed, refusing_rule, occ_symbol FROM long_term_prediction").fetchone()
    assert row is not None and row["risk_allowed"] == 0 and row["refusing_rule"] == "R23", dict(row) if row else None
    stub = SimpleNamespace(conn=conn, config=dict(engine.config))
    Application._record_refusals(stub, now, result)
    rows = conn.execute("SELECT rule_code, detail, contract_id FROM rejection WHERE rule_code = 'R23'").fetchall()
    assert len(rows) == 1, "one refusal row a cycle, from the existing writer"
    assert "long-term" in rows[0]["detail"].lower() and "09:50" in rows[0]["detail"]


def test_the_first_buy_cut_sent_an_entry_read():
    """The entry read is sent only for an ALLOWED candidate: a candidate refused by R23 sends no request at all."""
    calls: list = []

    def reader(occs):
        calls.append(occs)
        raise RuntimeError("the reader must not be asked for a refused candidate")

    engine, _ = _engine_at(at(9, 40), entry_reads=reader)
    result = engine.tick(at(9, 40))
    assert not calls and not _entries(result), calls


def test_the_gate_first_walk_raised_when_every_alternative_was_refused_by_r23():
    """The gate-first shadow walks up to 40 alternatives after a refused live pick; all fail R23 and it records `exhausted`. It never raises
    and never reaches an order (accepted cost: about 7 ms a cycle, record only)."""
    engine, _ = _engine_at(at(9, 40))
    result = engine.tick(at(9, 40))
    assert not _entries(result)
    assert not [e for e in result.errors if "gate" in e.lower() and "fault" in e.lower()], result.errors


# ------------------------------------------------------------------------------------------ the replay and the panel
def test_the_blockers_panel_did_not_name_r23():
    """`/api/blockers` reads the refusal ledger for the rules a `long_term` buy meets: R23 is one of them, and its words say long-term."""
    from tbot.web import api

    assert "R23" in api.LONG_TERM_GATE_RULES
    assert api._refusal_names_long_term(_r23(_candidate(now=at(9, 40)), at(9, 40)).detail)


def test_the_replay_and_the_live_engine_disagreed_about_r23():
    """The older exit replay classifies every live rule: R23 is applied in full (a no-op for every untagged candidate the replay builds)."""
    from tbot.research import intraday_exit_replay as replay

    names = {fn.__name__ for fn in replay.RULES_APPLIED} if not isinstance(replay.RULES_APPLIED[0], str) else set(replay.RULES_APPLIED)
    assert "r23_long_term_first_entry" in names, names


def test_the_rule_loops_gate_table_said_r22_was_the_last_rule():
    """The nightly loop's gate notes say the rule list that runs: R1-R23."""
    from tbot.shadow_learning.rules import interpret

    texts = " ".join(g.gate for tables in (interpret._COMMON_GATES, *interpret.GATE_TABLES.values()) for g in tables)
    assert "R1-R23" in texts and "R1-R22 " not in texts, texts[:300]


def test_the_boot_never_said_when_long_term_starts_buying(caplog):
    """One INFO line a boot, with the value, its source and the way back; it says when the first buy may be made."""
    from tbot.learning.long_term_entry_boot import report_long_term_first_entry

    with caplog.at_level(logging.INFO):
        report_long_term_first_entry(load_config(env={}), DEFAULTS, {}, {})
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "long_term first buy: from 09:50 ET" in text and KEY in text and "Rollback" in text and "1" in text, text
    assert "direction is read from 09:31" in text


def test_the_boot_line_built_its_clock_from_a_typed_0930(monkeypatch, caplog):
    """RL fix round 1 (N5, 27 Nov 2026): the boot line's clock is the exchange calendar's open plus the minutes, as R23 reads it, never a typed
    09:30. A calendar that says the open is 09:45 gives 10:05 for 20 minutes; a calendar that cannot answer gives no clock at all, and the line says so
    (display only: R23 itself reads `session_for` at every decision)."""
    import tbot.market_calendar as mc
    from tbot.learning.long_term_entry_boot import report_long_term_first_entry

    real = mc.session_for

    def late_open(day):
        session = real(day)
        return None if session is None else dataclasses.replace(session, open=session.open.replace(hour=9, minute=45))

    monkeypatch.setattr(mc, "session_for", late_open)
    with caplog.at_level(logging.INFO):
        report_long_term_first_entry(load_config(env={}), DEFAULTS, {}, {})
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "long_term first buy: from 10:05 ET" in text and "09:50" not in text, text
    caplog.clear()
    monkeypatch.setattr(mc, "session_for", lambda day: None)
    with caplog.at_level(logging.INFO):
        report_long_term_first_entry(load_config(env={}), DEFAULTS, {}, {})
    blind = " ".join(r.getMessage() for r in caplog.records)
    assert "09:50" not in blind and "calendar" in blind and "20 minutes" in blind, blind


def test_the_boot_line_said_09_50_for_a_changed_key(caplog):
    from tbot.learning.long_term_entry_boot import report_long_term_first_entry

    with caplog.at_level(logging.INFO):
        report_long_term_first_entry({**load_config(env={}), KEY: 30.0}, DEFAULTS, {KEY: 30.0}, {})
    assert "from 10:00 ET" in " ".join(r.getMessage() for r in caplog.records)


def test_the_first_buy_build_added_an_order_site():
    """No order site was added: `broker.submit(` 3 and `OrderIntent(` 2 in engine.py, 0 and 4 in app.py, as before; R23 sits in rules.py."""
    engine = (SRC / "engine.py").read_text()
    app = (SRC / "app.py").read_text()
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites are a SITE pin (tests/_order_sites.py), true on every tree of the removal and on the rollback tree
    assert_order_sites(engine, app)
    tree = ast.parse((SRC / "risk" / "rules.py").read_text())
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "r23_long_term_first_entry")
    names = {getattr(n.func, "attr", getattr(n.func, "id", "")) for n in ast.walk(fn) if isinstance(n, ast.Call)}
    assert not names & {"submit", "OrderIntent", "write", "execute", "open"}, names
