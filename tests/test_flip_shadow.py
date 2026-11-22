"""FLIP-A, the reversal shadow (``tbot.shadow_learning.research.flip_shadow``).

Every test here is named after a mistake, and each was proved by reinstating that mistake and
watching the named test fail. A test that passes both ways is decoration and worse than none.

The module is pure: nothing here uses the network, a broker, a model or the live ledger. The
standard scenario's numbers are worked out by hand in ``tests/_flip_shadow_support.py``.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tbot.broker.fees import round_trip_fees
from tbot.compute import contract_selection as cs
from tbot.data import events as ev
from tbot.learning.evidence import MIN_INDEPENDENT
from tbot.learning.reading_prior import _FORBIDDEN_FIELD_SUBSTRINGS
from tbot.market_calendar import ET, session_for
from tbot.research.readiness import MIN_TRADING_DAYS
from tbot.shadow_learning.research import flip_shadow as fs
from tests import _flip_shadow_support as sup
from tests._flip_shadow_support import DAY, NOW, at

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "src" / "tbot" / "shadow_learning" / "research" / "flip_shadow.py"
DESIGN = ROOT / "docs" / "audit" / "DESIGN-flip-a-protocol.md"
REGISTERED_HASH = "581781d1f326c1e58575d34bd5e30248531ad77e6072dc8769dd0c2ef7e39891"
HALF_DAY = dt.date(2026, 11, 27)        # the Friday after Thanksgiving: a 13:00 ET close, EST


def expected_fees(ask: float, day: dt.date = DAY) -> float:
    return max(0.12, round_trip_fees(1, 1, ask, day))


def bars_of(closes, **kw):
    day = next(iter(closes)).date()
    return fs.minute_bars(sup.bar_records(closes, day=day, **kw), day).bars


# =============================================================== registration
def test_the_flip_protocol_differs_from_the_registered_one():
    """The registration of record is a hash. Changing any value is a new trial."""
    blob = json.dumps(fs.PROTOCOL, sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(blob.encode()).hexdigest() == REGISTERED_HASH
    assert fs.protocol_hash(fs.PROTOCOL) == REGISTERED_HASH
    assert fs.PROTOCOL_HASH == REGISTERED_HASH
    changed = copy.deepcopy(fs.PROTOCOL)
    changed["contract"]["budget_usd"] = 172.28
    assert fs.protocol_hash(changed) != REGISTERED_HASH, "the hash ignores the budget"


def test_the_flip_design_doc_carries_a_different_protocol_than_the_module():
    """The tracked design document is the registration readers see: it carries the JSON verbatim."""
    text = DESIGN.read_text()
    block = re.search(r"```json\n(.*?)\n```", text, re.S)
    assert block, "the design document holds no json block"
    assert json.loads(block.group(1)) == fs.PROTOCOL
    assert REGISTERED_HASH in text


def test_a_flip_rule_constant_differs_from_the_registered_protocol():
    """Each rule constant is also written in the registered text; none may drift from it."""
    p = fs.PROTOCOL
    assert p["contract"]["budget_usd"] == fs.BUDGET_USD
    assert p["contract"]["picker_config"] == fs.PICKER_CONFIG
    assert p["contract"]["quantity"] == fs.QUANTITY
    assert dt.date.fromisoformat(p["first_registered_session"]) == fs.FIRST_REGISTERED_SESSION
    st = p["statistic"]
    assert st["bar_abs_t"] == fs.BAR_ABS_T and st["holm_fwer"] == fs.HOLM_FWER
    assert list(fs.LOOKS) == st["looks_observations_per_arm"]
    assert fs.FLOOR_OBSERVATIONS == st["floor_observations"] == MIN_INDEPENDENT
    assert fs.FLOOR_SESSIONS == st["floor_sessions"] == MIN_TRADING_DAYS
    n, seed = re.search(r"(\d+) resamples, seed (\d+)", st["interval"]).groups()
    assert (int(n), int(seed)) == (fs.BOOTSTRAP_RESAMPLES, fs.BOOTSTRAP_SEED)
    assert float(re.search(r">= (0\.\d+)", p["first_leg"]).group(1)) == fs.FIRST_LEG_THRESHOLD
    assert "09:30 to 09:59" in p["first_leg"] and fs.FIRST_LEG_BARS == 30
    assert float(re.search(r">= (0\.\d+) \*", p["give_back"]).group(1)) == fs.GIVE_BACK_FRACTION
    assert int(re.search(r"within (\d+) minutes", p["give_back"]).group(1)) == fs.GIVE_BACK_WINDOW_MIN
    hh, mm, flat, hold = re.search(r"min\((\d+):(\d+), session\.close - (\d+) min - (\d+) min\)",
                                   p["cutoff"]).groups()
    assert dt.time(int(hh), int(mm)) == fs.CUTOFF_CLOCK
    assert (int(flat), int(hold)) == (fs.FLATTEN_BEFORE_CLOSE_MIN, fs.CUTOFF_HOLD_MIN)
    assert int(re.search(r"entry \+ (\d+) min", p["rules"]["F-FOLLOW"]).group(1)) == fs.FOLLOW_MAX_HOLD_MIN
    assert int(re.search(r"entry \+ (\d+) min", p["rules"]["F-OPP"]).group(1)) == fs.OPP_HOLD_MIN
    assert float(re.search(r"within (\d+) s", p["fill"]).group(1)) == fs.MAX_GAP_S
    assert float(re.search(r"max\((0\.\d+),", p["pricing"]).group(1)) == fs.FEE_FLOOR_USD
    assert int(re.search(r"(\d+)% of its", p["continuity"]).group(1)) / 100 == fs.CONTINUITY_FLOOR
    assert tuple(p["rules"]) == fs.ARMS
    assert fs.STRATA[0] == "primary"
    assert list(fs.STRATA[1:]) == p["strata"]["reported_never_pooled"]


# ===================================================================== the tape
def test_the_flip_first_leg_was_read_from_the_drives_state_instead_of_the_tape():
    """The trigger comes from the bars book. A snapshot's own print says nothing about it."""
    # the snapshots print +1.5% all session, the tape is flat: there is no first leg
    drifting = [dataclasses.replace(s, und=101.5) for s in sup.standard_snaps()]
    flat = sup.bar_records(sup.path(DAY, [(9, 30, 100.0)]), day=DAY)
    out = sup.evaluate(fs, sup.World(drifting), flat)
    assert out["excluded_reason"] is None
    assert out["decision"]["first_leg"] is None
    assert {a: g["reason"] for a, g in out["grades"].items()} == {
        "F-FOLLOW": "no_first_leg", "F-OPP": "no_first_leg"}
    # the converse: the prints sit at the open, the tape moved 1.2%
    quiet = [dataclasses.replace(s, und=sup.OPEN_PX) for s in sup.standard_snaps()]
    _, _, out2 = sup.standard_session(fs)
    out3 = sup.evaluate(fs, sup.World(quiet), sup.bar_records(sup.standard_path(), day=DAY))
    assert out3["decision"]["first_leg"] == out2["decision"]["first_leg"]
    assert out3["decision"]["first_leg"]["direction"] == "up"


def test_the_flip_module_read_the_drives_state_or_the_ledger():
    """Structural: the first leg has no path from the drive's log, its config, or any database."""
    imported = set()
    for node in ast.walk(ast.parse(MODULE.read_text())):
        if isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
            imported.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    for forbidden in ("sqlite3", "tbot.shadow_learning.compute.opening_drive", "tbot.config", "tbot.storage", "tbot.shadow_learning.storage",
                      "tbot.paper_trading.storage",
                      "tbot.storage.trades", "tbot.storage.roundtrips"):
        assert forbidden not in imported, f"the module imports {forbidden}"
    assert "OpeningDriveLog" not in MODULE.read_text()


def test_the_flip_signal_read_a_bar_before_it_closed():
    """A bar stamped 09:40 is complete at 09:41:00. Nothing decided on it can precede that."""
    _, _, out = sup.standard_session(fs)
    leg, gb = out["decision"]["first_leg"], out["decision"]["give_back"]
    stamp = lambda s: dt.datetime.fromisoformat(s)  # noqa: E731
    assert stamp(leg["signal_at"]) - stamp(leg["bar_ts"]) == dt.timedelta(seconds=60)
    assert stamp(gb["signal_at"]) - stamp(gb["bar_ts"]) == dt.timedelta(seconds=60)
    for arm, g in out["grades"].items():
        assert stamp(g["entry_s0"]["ingest_ts"]) >= stamp(g["signal_at"]), (
            f"{arm} filled before the bar that signalled it had closed")
    # the signal is exactly the bar's close, so a snapshot received while the bar was still forming
    # (09:40:05) is the decision snapshot and the fill is the first one after the close
    assert out["grades"]["F-FOLLOW"]["decision_snapshot"].endswith("13:40:05+00:00")
    assert out["grades"]["F-FOLLOW"]["entry_s0"]["snapshot"].endswith("13:41:05+00:00")


def test_the_flip_used_a_bar_version_that_was_never_served_as_final():
    """A held version was never a bar anyone had: the next final bar is the first leg."""
    closes = sup.standard_path()
    records = sup.bar_records(closes, day=DAY, no_final={(9, 40)})
    reading = fs.minute_bars(records, DAY)
    assert reading.held_only == 1
    assert dt.datetime(2026, 10, 6, 9, 40, tzinfo=ET) not in {b.ts for b in reading.bars}
    session = session_for(DAY)
    leg = fs.find_first_leg(reading.bars, 100.0, session)
    assert leg is not None and leg.bar.ts.astimezone(ET).strftime("%H:%M") == "09:41"
    assert leg.missing_bars_before == 1, "the hole in the tape must be on the record"


def test_a_revised_flip_bar_was_read_at_its_later_version():
    """A bar revised after it was served: the version the live system had first is the one used."""
    base = sup.bar_records(sup.path(DAY, [(9, 30, 100.0)]), day=DAY)
    stamp = dt.datetime(2026, 10, 6, 9, 40, tzinfo=ET)
    common = {"symbol": "TSLA", "interval": "1m", "source": "webull", "endpoint": "api.webull.com",
              "delay_minutes": 0.0, "bar_ts": stamp.isoformat()}

    def version(c, h, final_at):
        return [{"kind": "version", **common, "o": 100.0, "h": c + 0.1, "l": 99.9, "c": c, "v": 1.0,
                 "content_hash": h, "first_seen": final_at.isoformat()},
                {"kind": "final", **common, "content_hash": h, "final_at": final_at.isoformat(),
                 "confirmed_by": final_at.isoformat()}]

    first = version(100.5, "aaa", dt.datetime(2026, 10, 6, 9, 41, 2, tzinfo=ET))
    revised = version(101.2, "bbb", dt.datetime(2026, 10, 6, 9, 43, 0, tzinfo=ET))
    others = [r for r in base if r["bar_ts"] != stamp.isoformat()]
    reading = fs.minute_bars([*others, *first, *revised], DAY)
    chosen = next(b for b in reading.bars if b.ts == stamp)
    assert chosen.close == 100.5 and reading.revised == 1
    assert fs.find_first_leg(reading.bars, 100.0, session_for(DAY)) is None, (
        "the later revision (+1.2%) became a trigger the live system never saw")


def test_the_flip_bar_of_another_source_was_blended_into_the_tape():
    """Another symbol, interval or source is counted and refused, never mixed in."""
    base = sup.bar_records(sup.path(DAY, [(9, 30, 100.0)]), day=DAY)
    other = sup.bar_records(sup.path(DAY, [(9, 30, 100.0), (9, 35, 105.0)]), day=DAY,
                            source="yahoo")
    odd = [{**r, "interval": "5m"} for r in sup.bar_records(sup.standard_path(), day=DAY)]
    reading = fs.minute_bars([*base, *other, *odd], DAY)
    assert reading.foreign == len(other) + len(odd)
    assert fs.find_first_leg(reading.bars, 100.0, session_for(DAY)) is None


def test_a_flip_bar_with_a_naive_stamp_was_read_as_utc():
    """A naive bar stamp is an error, not a default-to-UTC: counted and not used."""
    records = sup.bar_records(sup.standard_path(), day=DAY)
    naive = [{**r, "bar_ts": r["bar_ts"][:19]} if r["kind"] == "version" else r for r in records]
    reading = fs.minute_bars(naive, DAY)
    assert reading.bars == () and reading.bad_stamp > 0


def test_a_naive_timestamp_was_guessed_to_be_utc():
    world = sup.World(sup.standard_snaps())
    records = sup.bar_records(sup.standard_path(), day=DAY)
    with pytest.raises(ValueError, match="naive"):
        sup.evaluate(fs, world, records, now=dt.datetime(2026, 10, 6, 21, 34))
    with pytest.raises(ValueError, match="naive"):
        fs.new_document(dt.datetime(2026, 10, 6, 21, 34))
    with pytest.raises(ValueError, match="naive"):
        fs.fill_snapshot(world.timeline, dt.datetime(2026, 10, 6, 9, 41), None)


def test_the_market_date_was_taken_from_utc():
    """At 21:34 ET the UTC date is already tomorrow. Written that evening is not a late write."""
    assert NOW.astimezone(dt.UTC).date() == DAY + dt.timedelta(days=1)
    _, _, out = sup.standard_session(fs, now=NOW)
    assert out["decision"]["late_write"] is False
    _, _, later = sup.standard_session(fs, now=NOW + dt.timedelta(days=1))
    assert later["decision"]["late_write"] is True


# ================================================================== the give-back
def _leg_and_bars(day, drop_at, *, until=(13, 30), high=102.0):
    pts = [(9, 30, 100.0), (9, 40, 101.2), (9, 41, high), (drop_at[0], drop_at[1], 100.9)]
    bars = bars_of(sup.path(day, pts, until=until))
    session = session_for(day)
    return fs.find_first_leg(bars, 100.0, session), bars, session


def test_the_flip_top_was_chosen_with_hindsight():
    """The extreme is the one known at the bar. A later, higher high must not move the signal."""
    pts = [(9, 30, 100.0), (9, 40, 101.2), (9, 41, 102.0), (10, 5, 100.9), (10, 30, 104.0)]
    bars = bars_of(sup.path(DAY, pts))
    session = session_for(DAY)
    leg = fs.find_first_leg(bars, 100.0, session)
    gb = fs.find_give_back(bars, leg, session)
    assert gb is not None
    assert gb.bar.ts.astimezone(ET).strftime("%H:%M") == "10:05"
    assert gb.extreme == 102.0
    # with the day's hindsight (a 104.00 top) the next bar after the leg, 101.00, would already
    # "have given back half" of a 4.00 move
    upto = [b for b in bars if b.ts <= gb.bar.ts]
    assert fs.find_give_back(upto, leg, session) == gb, "later bars changed an earlier signal"


def test_the_flip_give_back_was_measured_from_the_wrong_side_on_a_down_leg():
    """Mirror: a down leg gives back when the close rises half way back from the running low."""
    pts = [(9, 30, 100.0), (9, 40, 98.8), (9, 41, 98.0), (9, 55, 98.5), (10, 5, 99.1)]
    bars = bars_of(sup.path(DAY, pts))
    session = session_for(DAY)
    leg = fs.find_first_leg(bars, 100.0, session)
    assert leg.direction == "down" and leg.signal_at.astimezone(ET).strftime("%H:%M") == "09:41"
    gb = fs.find_give_back(bars, leg, session)
    assert gb.bar.ts.astimezone(ET).strftime("%H:%M") == "10:05"      # 98.0 + 0.5 * 2.0 = 99.0
    assert gb.extreme == 98.0


@pytest.mark.parametrize(("drop_at", "taken"), [((11, 40), True), ((11, 41), False)])
def test_a_flip_give_back_after_the_two_hour_window_was_taken(drop_at, taken):
    """Within 120 minutes of the first-leg signal (09:41:00): a close at 11:41:00 is in, 11:42:00 out."""
    leg, bars, session = _leg_and_bars(DAY, drop_at)
    gb = fs.find_give_back(bars, leg, session)
    assert (gb is not None) is taken


@pytest.mark.parametrize(("drop_at", "taken"), [((11, 38), True), ((11, 39), False)])
def test_a_flip_give_back_after_the_cutoff_was_taken_on_a_half_day(drop_at, taken):
    """The cutoff is min(12:00, close - 81 min): 11:39 on a 13:00 close, never a hard 12:00."""
    leg, bars, session = _leg_and_bars(HALF_DAY, drop_at, until=(12, 59))
    assert fs.cutoff_at(session).astimezone(ET).strftime("%H:%M") == "11:39"
    assert (fs.find_give_back(bars, leg, session) is not None) is taken
    assert fs.cutoff_at(session_for(DAY)).astimezone(ET).strftime("%H:%M") == "12:00"


def test_a_flip_hold_ran_past_the_session_flatten_on_a_half_day():
    """A 60-minute hold that would end after the 12:40 flatten is not a 60-minute observation."""
    pts = [(9, 30, 100.0), (9, 40, 101.2), (9, 41, 102.0), (11, 37, 100.9)]
    closes = sup.path(HALF_DAY, pts, until=(12, 59))
    records = sup.bar_records(closes, day=HALF_DAY)
    snaps = sup.minutes((9, 30), (12, 59), day=HALF_DAY)
    # the give-back signals at 11:38:00; an on-time fill leaves room before the 12:40 flatten
    on_time = sup.evaluate(fs, sup.World(snaps), records, day=HALF_DAY)
    assert on_time["grades"]["F-OPP"]["outcome"] == "scored"
    exit_at = dt.datetime.fromisoformat(on_time["grades"]["F-OPP"]["exit_s0"]["ingest_ts"])
    assert exit_at <= dt.datetime(2026, 11, 27, 12, 40, tzinfo=ET)
    # a late fill (the next snapshot arrives 125 s after the signal) pushes it past the flatten
    pts2 = [(9, 30, 100.0), (9, 40, 101.2), (9, 41, 102.0), (11, 38, 100.9)]
    records2 = sup.bar_records(sup.path(HALF_DAY, pts2, until=(12, 59)), day=HALF_DAY)
    late = [s for s in snaps if s.ingest.astimezone(ET).strftime("%H:%M") not in ("11:39", "11:40")]
    out = sup.evaluate(fs, sup.World(late), records2, day=HALF_DAY)
    g = out["grades"]["F-OPP"]
    assert g["outcome"] == "excluded" and g["reason"] == "cut_by_flatten"
    assert "net_s1_usd" not in g, "a cut hold was priced"


# ============================================================= fills and the clock
def test_the_flip_filled_on_the_bar_that_fired_it():
    """A snapshot received at the signal instant is the decision's; the fill is the next one."""
    snaps = sup.standard_snaps()
    exact = sup.Snap(at(9, 41, 0), {sup.CALL: sup.Q(1.30, 1.34), sup.PUT: sup.Q(0.86, 0.90)})
    world = sup.World(sorted([*snaps, exact], key=lambda s: s.ingest))
    out = sup.evaluate(fs, world, sup.bar_records(sup.standard_path(), day=DAY))
    g = out["grades"]["F-FOLLOW"]
    assert g["decision_snapshot"].endswith("13:41:00+00:00"), "the snapshot at the signal is held"
    assert g["entry_s0"]["snapshot"].endswith("13:41:05+00:00")
    assert g["entry_s0"]["ask"] == 1.06, "filled on the decision snapshot's own quote"
    sig = at(9, 41, 0)
    fill, _ = fs.fill_snapshot(world.timeline, sig, exact.key)
    assert fill.ingest_ts == at(9, 41, 5)
    same, _ = fs.fill_snapshot(world.timeline, sig, None)
    assert same.ingest_ts == sig, "with no decision snapshot named, the instant itself qualifies"


def test_a_missed_flip_entry_was_filled_from_a_later_snapshot():
    """No snapshot within 130 s after the signal: missed, never filled from the next one."""
    keep = [s for s in sup.standard_snaps()
            if s.ingest.astimezone(ET).strftime("%H:%M") not in ("09:41", "09:42", "09:43")]
    out = sup.evaluate(fs, sup.World(keep), sup.bar_records(sup.standard_path(), day=DAY))
    g = out["grades"]["F-FOLLOW"]
    assert g["outcome"] == "excluded" and g["reason"] == "missed_entry"
    assert "net_s1_usd" not in g
    # the opposite leg is its own observation and is unaffected
    assert out["grades"]["F-OPP"]["outcome"] == "scored"


def test_a_missed_flip_decision_snapshot_was_borrowed_from_before_the_gap():
    """The decision needs a snapshot no older than 130 s at the signal; an older one is not it."""
    keep = [s for s in sup.standard_snaps()
            if s.ingest.astimezone(ET).strftime("%H:%M") not in ("09:39", "09:40")]
    out = sup.evaluate(fs, sup.World(keep), sup.bar_records(sup.standard_path(), day=DAY))
    arm = out["decision"]["arms"]["F-FOLLOW"]
    assert arm["outcome"] == "excluded" and arm["reason"] == "missed_decision"
    assert out["grades"]["F-FOLLOW"]["outcome"] == "excluded"


def test_the_flip_decision_read_a_snapshot_received_after_the_signal():
    """The pick is made on what had been received by the signal, not on the fill's chain."""
    ahead = sup.occ("C", 375)

    def extra(t):
        local = t.astimezone(ET)
        if (local.hour, local.minute) == (9, 41):         # only the post-signal snapshot has it
            return {ahead: sup.Q(1.40, 1.44, delta=0.60)}
        return {}

    snaps = sup.standard_snaps()
    snaps = [dataclasses.replace(s, quotes={**s.quotes, **extra(s.ingest)}) for s in snaps]
    out = sup.evaluate(fs, sup.World(snaps), sup.bar_records(sup.standard_path(), day=DAY))
    assert out["decision"]["arms"]["F-FOLLOW"]["pick"]["symbol"] == sup.CALL


# ================================================================ contract and price
def test_a_zero_day_contract_was_picked_for_a_flip(monkeypatch):
    """A contract expiring today outranks everything on delta; it must never reach the picker."""
    def extra(t):
        return {sup.occ("C", 372, DAY): sup.Q(0.80, 0.84, delta=0.55, expiry=DAY),
                sup.occ("P", 345, DAY): sup.Q(0.80, 0.84, delta=-0.55, expiry=DAY)}

    snaps = sup.standard_snaps(extra=extra)
    # the drive's own one-day floor would also refuse these; switch it off to prove this layer
    monkeypatch.setattr(cs, "MIN_DTE", 0)
    out = sup.evaluate(fs, sup.World(snaps), sup.bar_records(sup.standard_path(), day=DAY))
    picks = {a: out["decision"]["arms"][a]["pick"] for a in fs.ARMS}
    assert picks["F-FOLLOW"]["symbol"] == sup.CALL and picks["F-OPP"]["symbol"] == sup.PUT
    for p in picks.values():
        assert dt.date.fromisoformat(p["expiry"]) > DAY
    chain = sup.World(snaps).chain_at(sup.World(snaps).timeline.snaps[10])
    assert fs.pick_leg(chain, "C", DAY).expiry > DAY


def test_an_adjusted_contract_was_picked_for_a_flip():
    """The pick is the bot's own: an adjusted contract (a changed option root) is never chosen, whatever
    its delta. The shadow does not carry a second ranking rule."""
    adjusted = f"TSLA1{sup.EXPIRY:%y%m%d}C00372000"

    def extra(t):
        return {adjusted: sup.Q(1.00, 1.04, delta=0.55, root="TSLA1")}

    out = sup.evaluate(fs, sup.World(sup.standard_snaps(extra=extra)),
                       sup.bar_records(sup.standard_path(), day=DAY))
    assert out["decision"]["arms"]["F-FOLLOW"]["pick"]["symbol"] == sup.CALL
    # a rule of its own ("highest delta wins") would have taken the adjusted contract
    chain = sup.World(sup.standard_snaps(extra=extra))
    chain = chain.chain_at(chain.timeline.snaps[20])
    assert max((leg for leg in chain.legs if leg.right == "C"), key=lambda x: x.abs_delta
               ).occ_symbol == adjusted
    _, _, std = sup.standard_session(fs)
    assert std["decision"]["dividend_tracked"] is False, "no dividend is implied by silence"


def test_a_drive_config_change_moved_the_flip_pick(monkeypatch):
    """The settings are the protocol's. The live configuration cannot move a registered pick."""
    import tbot.config as cfg

    def boom(*a, **k):
        raise AssertionError("the pick read the live configuration")

    monkeypatch.setattr(cfg, "load_config", boom)
    _, _, out = sup.standard_session(fs)
    assert out["decision"]["arms"]["F-FOLLOW"]["pick"]["symbol"] == sup.CALL
    # and the pinned budget really is the one in force: a $0.80 ask costs $80, a $2.00 ask $200
    world = sup.World(sup.standard_snaps(call_base=(1.95, 2.00)))
    out2 = sup.evaluate(fs, world, sup.bar_records(sup.standard_path(), day=DAY))
    assert out2["decision"]["arms"]["F-FOLLOW"]["outcome"] == "none"
    assert out2["decision"]["arms"]["F-FOLLOW"]["reason"] == "no_contract"


def test_the_opposite_leg_was_credited_with_the_follow_legs_profit():
    """F-OPP buys the other side: its own contract, its own quotes, its own 60-minute exit."""
    _, _, out = sup.standard_session(fs)
    follow, opp = out["grades"]["F-FOLLOW"], out["grades"]["F-OPP"]
    assert (follow["right"], follow["symbol"]) == ("C", sup.CALL)
    assert (opp["right"], opp["symbol"]) == ("P", sup.PUT)
    assert follow["exit_kind"] == "give_back" and opp["exit_kind"] == "clock"
    assert follow["gross_s0_usd"] == pytest.approx(54.0)       # (1.60 - 1.06) * 100
    assert opp["gross_s0_usd"] == pytest.approx(20.0)          # (1.10 - 0.90) * 100
    assert follow["net_s0_usd"] == pytest.approx(54.0 - expected_fees(1.06))
    assert opp["net_s0_usd"] == pytest.approx(20.0 - expected_fees(0.90))
    assert follow["net_s0_usd"] != opp["net_s0_usd"]
    # one hour after its own fill (10:06:05), not the call's exit and not 120 minutes
    assert opp["exit_s0"]["ingest_ts"].endswith("15:06:05+00:00")


def test_a_flip_was_charged_one_spread_instead_of_two():
    """Every trade crosses the spread: buy the ask, sell the bid. Two trades are two spreads."""
    wide_call = {(9, 41): (0.90, 1.30), (10, 6): (1.60, 2.00), (9, 42): (0.90, 1.30),
                 (10, 7): (1.60, 2.00)}
    wide_put = {(10, 6): (0.50, 0.90), (11, 6): (1.10, 1.50), (10, 7): (0.50, 0.90),
                (11, 7): (1.10, 1.50)}
    world = sup.World(sup.standard_snaps(call=wide_call, put=wide_put))
    out = sup.evaluate(fs, world, sup.bar_records(sup.standard_path(), day=DAY))
    follow, opp = out["grades"]["F-FOLLOW"], out["grades"]["F-OPP"]
    assert follow["gross_s0_usd"] == pytest.approx((1.60 - 1.30) * 100)     # not the mids' 70
    assert opp["gross_s0_usd"] == pytest.approx((1.10 - 0.90) * 100)        # not the mids' 60
    spread_paid = (1.30 - 0.90) + (2.00 - 1.60) + (0.90 - 0.50) + (1.50 - 1.10)
    mids = ((1.80 - 1.10) + (1.30 - 0.70)) * 100
    assert follow["gross_s0_usd"] + opp["gross_s0_usd"] == pytest.approx(mids - spread_paid * 50)


def test_the_flip_net_charged_less_than_the_bots_fee_model():
    """Fees are never less than the bot's own model, and never less than the $0.12 floor."""
    _, _, out = sup.standard_session(fs)
    for arm, ask in (("F-FOLLOW", 1.06), ("F-OPP", 0.90)):
        g = out["grades"][arm]
        assert g["fees_s0_usd"] >= round_trip_fees(1, 1, ask, DAY) - 1e-6
        assert g["fees_s0_usd"] >= 0.12
        assert g["fees_s0_usd"] == pytest.approx(expected_fees(ask), abs=1e-5)
    # a dear premium: the model's regulatory fees dominate the floor
    assert fs.trade_fees(100.0, DAY) == pytest.approx(round_trip_fees(1, 1, 100.0, DAY))
    assert fs.trade_fees(100.0, DAY) > 0.12
    assert fs.trade_fees(0.01, DAY) >= 0.12


def test_the_pessimistic_price_was_not_pessimistic():
    """S1 is min(S0, the same trade one snapshot later): never kinder than the plain price."""
    kinder_call = {**sup.CALL_MODEL, (9, 42): (0.90, 0.94), (10, 7): (1.90, 1.94)}
    world = sup.World(sup.standard_snaps(call=kinder_call))
    out = sup.evaluate(fs, world, sup.bar_records(sup.standard_path(), day=DAY))
    g = out["grades"]["F-FOLLOW"]
    assert g["net_delayed_usd"] > g["net_s0_usd"], "the fixture must make the delayed trade kinder"
    assert g["net_s1_usd"] == pytest.approx(g["net_s0_usd"])
    _, _, std = sup.standard_session(fs)
    for arm, g in std["grades"].items():
        assert g["net_s1_usd"] <= g["net_s0_usd"] + 1e-9, arm
        assert g["net_s1_usd"] == pytest.approx(min(g["net_s0_usd"], g["net_delayed_usd"]))
    s1 = std["grades"]["F-FOLLOW"]
    assert s1["net_s1_usd"] == pytest.approx((1.50 - 1.09) * 100 - expected_fees(1.09))


def test_a_flip_with_an_unpriced_delay_was_scored_at_the_kinder_price():
    """If the delayed trade cannot be priced the observation is excluded, not scored at S0."""
    keep = [s for s in sup.standard_snaps()
            if s.ingest.astimezone(ET).strftime("%H:%M") not in ("10:07", "10:08")]
    out = sup.evaluate(fs, sup.World(keep), sup.bar_records(sup.standard_path(), day=DAY))
    g = out["grades"]["F-FOLLOW"]
    assert g["outcome"] == "excluded" and g["reason"] == "s1_unpriced"
    assert "net_s1_usd" not in g and g["net_s0_usd"] > 0, "S0 stays on the record as a description"


def test_a_missing_bid_at_the_exit_was_read_as_zero():
    """An absent bid is unknown: the observation is excluded, not scored as a total loss."""
    blind = {**sup.CALL_MODEL, (10, 6): (None, 1.64)}
    out = sup.evaluate(fs, sup.World(sup.standard_snaps(call=blind)),
                       sup.bar_records(sup.standard_path(), day=DAY))
    g = out["grades"]["F-FOLLOW"]
    assert g["outcome"] == "excluded" and g["reason"] == "bad_quote"
    assert "net_s0_usd" not in g and "net_s1_usd" not in g


def test_a_recorded_zero_bid_was_dropped_as_unknown():
    """A recorded bid of 0.00 is a real zero: the contract is worth nothing and that is the result."""
    dead = {**sup.CALL_MODEL, (10, 6): (0.0, 0.05), (10, 7): (0.0, 0.05)}
    out = sup.evaluate(fs, sup.World(sup.standard_snaps(call=dead)),
                       sup.bar_records(sup.standard_path(), day=DAY))
    g = out["grades"]["F-FOLLOW"]
    assert g["outcome"] == "scored"
    assert g["gross_s0_usd"] == pytest.approx(-1.06 * 100)
    assert g["net_s0_usd"] == pytest.approx(-106.0 - expected_fees(1.06))


def test_a_contract_absent_at_the_exit_was_priced_from_a_neighbour():
    """If the contract is not quoted on the exit snapshot, the observation is unpriced."""
    def extra(t):
        return {}

    snaps = sup.standard_snaps(extra=extra)
    for s in snaps:
        if s.ingest.astimezone(ET).strftime("%H:%M") == "10:06":
            s.quotes.pop(sup.CALL)
    out = sup.evaluate(fs, sup.World(snaps), sup.bar_records(sup.standard_path(), day=DAY))
    g = out["grades"]["F-FOLLOW"]
    assert g["outcome"] == "excluded" and g["reason"] == "leg_absent_at_exit"


def test_a_contract_absent_at_the_fill_was_priced_from_a_neighbour():
    snaps = sup.standard_snaps()
    for s in snaps:
        if s.ingest.astimezone(ET).strftime("%H:%M") == "09:41":
            s.quotes.pop(sup.CALL)
    out = sup.evaluate(fs, sup.World(snaps), sup.bar_records(sup.standard_path(), day=DAY))
    g = out["grades"]["F-FOLLOW"]
    assert g["outcome"] == "excluded" and g["reason"] == "leg_absent_at_entry"


def test_a_stale_venue_stamp_on_the_fill_quote_was_traded_against():
    """A quote the venue itself stamped more than 130 s old is not one that could be bought."""
    snaps = sup.standard_snaps()
    for s in snaps:
        if s.ingest.astimezone(ET).strftime("%H:%M") == "09:41":
            s.quotes[sup.CALL].age = 300.0
    out = sup.evaluate(fs, sup.World(snaps), sup.bar_records(sup.standard_path(), day=DAY))
    g = out["grades"]["F-FOLLOW"]
    assert g["outcome"] == "excluded" and g["reason"] == "bad_quote"


def test_a_flip_clock_exit_waited_for_a_give_back_that_never_came():
    """With no give-back F-FOLLOW sells 120 minutes after its fill; F-OPP has no trade at all."""
    pts = [(9, 30, 100.0), (9, 40, 101.2), (9, 41, 102.0)]
    out = sup.evaluate(fs, sup.World(sup.standard_snaps()),
                       sup.bar_records(sup.path(DAY, pts), day=DAY))
    follow = out["grades"]["F-FOLLOW"]
    assert follow["outcome"] == "scored" and follow["exit_kind"] == "clock"
    assert follow["exit_s0"]["ingest_ts"].endswith("15:41:05+00:00")     # 09:41:05 + 120 min = 11:41:05
    opp = out["grades"]["F-OPP"]
    assert (opp["outcome"], opp["reason"]) == ("none", "no_give_back")


def test_a_flip_give_back_fill_after_the_clock_exit_was_preferred():
    """'Whichever is first': a give-back filled after entry + 120 min loses to the clock exit."""
    pts = [(9, 30, 100.0), (9, 40, 101.2), (9, 41, 102.0), (11, 40, 100.9)]
    snaps = [s for s in sup.standard_snaps()
             if s.ingest.astimezone(ET).strftime("%H:%M") not in ("11:41",)]
    out = sup.evaluate(fs, sup.World(snaps), sup.bar_records(sup.path(DAY, pts), day=DAY))
    follow = out["grades"]["F-FOLLOW"]
    # signal 11:41:00, the next snapshot is 11:42:05, past the clock at 11:41:05
    assert follow["exit_kind"] == "clock"
    assert follow["exit_s0"]["ingest_ts"].endswith("15:40:05+00:00")     # the snapshot held at the clock


def test_a_give_back_with_no_fill_snapshot_fell_back_to_the_clock_exit():
    """A give-back whose fill was never recorded is an unknown exit, not a quiet clock exit."""
    keep = [s for s in sup.standard_snaps()
            if s.ingest.astimezone(ET).strftime("%H:%M") not in ("10:06", "10:07", "10:08")]
    out = sup.evaluate(fs, sup.World(keep), sup.bar_records(sup.standard_path(), day=DAY))
    g = out["grades"]["F-FOLLOW"]
    assert g["outcome"] == "excluded" and g["reason"] == "unknown_exit"


# ============================================================ exclusions and counts
def test_a_session_with_a_recording_gap_counted_as_a_session_without_a_trigger():
    """A night the machine slept through is not a session in which nothing happened."""
    sleepy = sup.minutes((9, 30), (10, 30))          # the book stops at 10:30
    records = sup.bar_records(sup.standard_path(), day=DAY)
    out = sup.evaluate(fs, sup.World(sleepy), records)
    assert out["excluded_reason"] == "not_recorded"
    assert out["grades"] == {} and "first_leg" not in out["decision"]
    assert out["decision"]["book"]["continuity"]["fraction"] < 0.9
    # a fully recorded, quiet session is a different thing: a counted session with no signal
    quiet = sup.evaluate(fs, sup.World(sup.standard_snaps()),
                         sup.bar_records(sup.path(DAY, [(9, 30, 100.0)]), day=DAY))
    assert quiet["excluded_reason"] is None
    doc = fs.new_document(NOW)
    fs.merge_record(doc, DAY, out, now=NOW)
    fs.merge_record(doc, DAY + dt.timedelta(days=1), quiet, now=NOW)
    s = fs.build_summary(doc)
    assert s["sessions_excluded"] == {"not_recorded": 1}
    assert s["arms"]["F-FOLLOW"]["no_signal"] == 1, "the slept-through night leaked into 'no signal'"


def test_a_hole_in_the_tape_counted_as_a_session_without_a_trigger():
    """No first leg seen and a third of the first half hour's bars missing: not recorded."""
    skip = {(9, m) for m in range(32, 42)}
    records = sup.bar_records(sup.path(DAY, [(9, 30, 100.0)]), day=DAY, skip=skip)
    out = sup.evaluate(fs, sup.World(sup.standard_snaps()), records)
    assert out["excluded_reason"] == "bars_not_recorded"
    records_ok = sup.bar_records(sup.path(DAY, [(9, 30, 100.0)]), day=DAY, skip={(9, 40)})
    ok = sup.evaluate(fs, sup.World(sup.standard_snaps()), records_ok)
    assert ok["excluded_reason"] is None, "one missing minute is under the floor's tolerance"


def test_a_session_with_no_official_open_was_given_an_estimated_one():
    out = sup.evaluate(fs, sup.World(sup.standard_snaps()), [])
    assert out["excluded_reason"] == "no_official_open"
    assert out["grades"] == {}


def test_the_flip_continuity_floor_counted_the_wrong_minutes():
    """Continuity is judged on the protocol's own window, 09:31 to cutoff + 61 minutes."""
    session = session_for(DAY)
    full = sup.World(sup.standard_snaps())
    c = fs.flip_continuity(full.timeline, session)
    assert (c.held_minutes, c.expected_minutes, c.ok) == (211, 211, True)
    # silence after 13:01 is outside the window and costs nothing
    short = sup.World(sup.minutes((9, 30), (13, 5)))
    assert fs.flip_continuity(short.timeline, session).ok
    # 89% of the window is under the floor, 90% is not
    snaps = sup.standard_snaps()
    drop = [s for i, s in enumerate(snaps) if 31 <= i < 31 + 24]       # 24 of 211 = 11.4% lost
    assert not fs.flip_continuity(sup.World([s for s in snaps if s not in drop]).timeline, session).ok
    drop = drop[:21]                                                    # 21 of 211 = 9.95% lost
    assert fs.flip_continuity(sup.World([s for s in snaps if s not in drop]).timeline, session).ok
    half = session_for(HALF_DAY)
    assert fs.flip_continuity(sup.World(sup.minutes((9, 30), (12, 45), day=HALF_DAY)).timeline,
                              half).expected_minutes == 190


def test_two_triggers_in_one_session_were_counted_as_two_observations():
    """One first leg a session: a second 1% excursion in the same half hour adds nothing."""
    # up 1.2% at 09:40, back to the open by 09:50 (the give-back), then DOWN 1.5% by 09:55
    pts = [(9, 30, 100.0), (9, 40, 101.2), (9, 41, 102.0), (9, 50, 100.0), (9, 55, 98.5),
           (10, 30, 101.5)]
    world = sup.World(sup.standard_snaps())
    out = sup.evaluate(fs, world, sup.bar_records(sup.path(DAY, pts), day=DAY))
    leg = out["decision"]["first_leg"]
    assert leg["direction"] == "up" and leg["signal_at"].endswith("13:41:00+00:00")
    assert out["decision"]["give_back"]["signal_at"].endswith("13:51:00+00:00")
    assert sorted(out["grades"]) == ["F-FOLLOW", "F-OPP"]
    assert out["grades"]["F-FOLLOW"]["right"] == "C" and out["grades"]["F-OPP"]["right"] == "P"
    doc = fs.new_document(NOW)
    fs.merge_record(doc, DAY, out, now=NOW)
    arms = fs.build_summary(doc)["arms"]
    assert arms["F-FOLLOW"]["scored"] == 1 and arms["F-OPP"]["scored"] == 1
    assert arms["F-FOLLOW"]["triggered"] == 1
    assert arms["F-FOLLOW"]["primary"]["n"] == 1 and arms["F-OPP"]["primary"]["n"] == 1


def test_a_flip_bars_provenance_blended_two_tiers():
    """A bar first served after the fill is final data but not what the bot had: its own label."""
    _, _, live = sup.standard_session(fs, served="live")
    _, _, after = sup.standard_session(fs, served="after")
    assert {g["bars_provenance"] for g in live["grades"].values()} == {"as_seen_live"}
    assert {g["bars_provenance"] for g in after["grades"].values()} == {"as_served_after"}


@pytest.mark.parametrize(("late_bar", "which"), [
    ((9, 40), "the first-leg bar"),         # the 09:40 bar closes at 09:41: it fired the first leg
    ((10, 5), "the give-back bar"),         # the 10:05 bar closes at 10:06: it fired the give-back
])
def test_a_flip_arm_labelled_live_leaned_on_a_bar_served_after_the_fill(late_bar, which):
    """Provenance is per bar, per arm. F-FOLLOW buys on the first-leg bar and sells on the give-back
    bar; F-OPP buys on the give-back bar and needs the first-leg bar to know which side. One bar
    served after the fill it decided makes that arm ``as_served_after``, and the other bars being
    live must not hide it. (A test that flipped every bar together could not tell the two apart.)"""
    world = sup.World(sup.standard_snaps())
    records = sup.bar_records(sup.standard_path(DAY), served="live", day=DAY, late={late_bar})
    grades = sup.evaluate(fs, world, records)["grades"]
    assert grades["F-FOLLOW"]["exit_kind"] == "give_back", "the fixture must exit on the give-back"
    assert {a: g["bars_provenance"] for a, g in grades.items()} == {
        "F-FOLLOW": "as_served_after", "F-OPP": "as_served_after"}, f"{which} was served late"
    control = sup.evaluate(fs, world, sup.bar_records(
        sup.standard_path(DAY), served="live", day=DAY))["grades"]
    assert {g["bars_provenance"] for g in control.values()} == {"as_seen_live"}


def test_a_flip_clock_exit_arm_was_labelled_by_a_give_back_bar_it_did_not_use():
    """F-FOLLOW that sold on the clock never leaned on the give-back bar: a late one must not
    relabel it. (F-OPP bought on that bar, so it is relabelled.)"""
    pts = [(9, 30, 100.0), (9, 31, 100.2), (9, 40, 101.2), (9, 41, 101.5), (9, 50, 102.0),
           (9, 51, 101.6), (11, 40, 100.9), (11, 41, 100.5)]
    # the give-back fires on the 11:40 bar, signal 11:41; the 11:41:05 snapshot was never recorded,
    # so its fill is the 11:42:05 one, after the 120-minute clock at 11:41:05: F-FOLLOW sells on the
    # clock and never used that bar
    snaps = [s for s in sup.standard_snaps() if s.ingest != sup.at(11, 41, 5)]
    world = sup.World(snaps)
    records = sup.bar_records(sup.path(DAY, pts, until=(13, 0)), served="live", day=DAY,
                              late={(11, 40)})
    out = sup.evaluate(fs, world, records)
    follow = out["grades"]["F-FOLLOW"]
    assert follow["exit_kind"] == "clock", "the fixture must reach the clock before the give-back"
    assert follow["bars_provenance"] == "as_seen_live"
    assert out["grades"]["F-OPP"]["bars_provenance"] == "as_served_after"


# ================================================================= strata
def _deliveries(when):
    return ev.ScheduledEvent("deliveries", when, "deliveries", source="test", confirmed=True,
                             blackout_before=dt.timedelta(0), blackout_after=dt.timedelta(minutes=30))


def _cpi(when):
    return ev.ScheduledEvent("CPI", when, "macro", source="test", confirmed=True,
                             blackout_before=dt.timedelta(minutes=30),
                             blackout_after=dt.timedelta(minutes=30))


CAL_EVENTS = (
    _deliveries(dt.datetime(2027, 1, 4, 9, 1, tzinfo=ET)),
    ev.ScheduledEvent("Q4 earnings", dt.datetime(2027, 1, 27, 16, 5, tzinfo=ET), "earnings",
                      source="test", confirmed=True, blackout_days_before=3),
    _deliveries(dt.datetime(2027, 4, 2, 9, 1, tzinfo=ET)),
    ev.ScheduledEvent("Q1 earnings", dt.datetime(2027, 4, 21, 16, 5, tzinfo=ET), "earnings",
                      source="test", confirmed=True, blackout_days_before=3),
)
CAL_MACRO = (_cpi(dt.datetime(2027, 1, 13, 8, 30, tzinfo=ET)),
             _cpi(dt.datetime(2027, 3, 10, 8, 30, tzinfo=ET)))


# What the REAL calendars say about four sessions of October 2026, all of them in the past. A row
# that reads where the real macro calendar ENDS does not belong here: 14 Dec 2026 read
# ``event_status_unknown`` because the real macro calendar ended on 10 Dec, and went red the day the
# BLS rows landed (DATA-4 review note N2). That case is built by hand below.
REAL_CALENDAR_STRATA = [
    (dt.date(2026, 10, 6), "primary"),
    (dt.date(2026, 10, 14), "event_morning"),         # CPI 08:30
    (dt.date(2026, 10, 2), "event_morning"),          # the Q3 deliveries release, 09:01
    (dt.date(2026, 10, 20), "r17"),                   # inside the earnings blackout
]


@pytest.mark.parametrize(("day", "stratum"), REAL_CALENDAR_STRATA)
def test_a_cpi_morning_was_pooled_with_ordinary_mornings(day, stratum):
    assert fs.stratum_of(day) == stratum


def _the_bls_rows_of_2027():
    """Hand-built stand-ins for the rows a person adds when the BLS pages are read: one CPI row
    and one jobs report row in January 2027, both confirmed."""
    return [
        ev.ScheduledEvent("CPI Jan 2027", dt.datetime(2027, 1, 13, 8, 30, tzinfo=ET), "macro",
                          source="test stand-in for a BLS row", confirmed=True,
                          blackout_before=dt.timedelta(minutes=30),
                          blackout_after=dt.timedelta(minutes=30)),
        ev.ScheduledEvent("jobs report Jan 2027", dt.datetime(2027, 1, 8, 8, 30, tzinfo=ET),
                          "macro", source="test stand-in for a BLS row", confirmed=True,
                          blackout_before=dt.timedelta(minutes=30),
                          blackout_after=dt.timedelta(minutes=30)),
    ]


def test_a_flip_strata_row_went_red_when_the_bls_rows_landed(monkeypatch):
    """DATA-4 review note N2: one row above expects ``event_status_unknown`` on 14 Dec 2026
    because the REAL macro calendar ends on 10 Dec. That is true by design today and false the
    day the 2027 BLS rows are added, so the repository's own refresh edit turned this file red
    for a reason that has nothing to do with the flip shadow.

    This lands the BLS rows in the real macro calendar, as the edit will, and asks every row of
    ``REAL_CALENDAR_STRATA`` again. Each row must still hold, so a row that reads the end of the
    real calendar cannot stay in that list."""
    monkeypatch.setattr(ev, "MACRO_SCHEDULE", [*ev.MACRO_SCHEDULE, *_the_bls_rows_of_2027()])
    for day, stratum in REAL_CALENDAR_STRATA:
        assert fs.stratum_of(day) == stratum, (
            f"{day}: {fs.stratum_of(day)!r}, not {stratum!r}, once the BLS rows are in the real "
            f"macro calendar")


def test_a_flip_early_close_or_covered_event_was_pooled_with_ordinary_mornings():
    tsla, macro = list(CAL_EVENTS), list(CAL_MACRO)
    assert fs.stratum_of(HALF_DAY, tsla=tsla, macro=macro) == "early_close"
    assert fs.stratum_of(dt.date(2026, 12, 15), tsla=tsla, macro=macro) == "primary"
    assert fs.stratum_of(dt.date(2027, 1, 13), tsla=tsla, macro=macro) == "event_morning"
    assert fs.stratum_of(dt.date(2027, 1, 25), tsla=tsla, macro=macro) == "r17"


def test_a_flip_session_past_the_last_macro_row_was_read_from_the_real_calendar_end():
    """The end-of-calendar case, on calendars built here. A session after the last macro row is
    ``event_status_unknown`` (an uncovered calendar is never event-free); one more row after it
    makes the same session ``primary``. Neither answer reads the real ``MACRO_SCHEDULE``, so adding
    the BLS rows to it moves nothing in this test (DATA-4 review note N2)."""
    tsla = list(CAL_EVENTS)
    ends_on_10_dec = [_cpi(dt.datetime(2026, 12, 10, 8, 30, tzinfo=ET))]
    day = dt.date(2026, 12, 14)
    assert fs.stratum_of(day, tsla=tsla, macro=ends_on_10_dec) == "event_status_unknown"
    one_more = [*ends_on_10_dec, _cpi(dt.datetime(2027, 1, 13, 8, 30, tzinfo=ET))]
    assert fs.stratum_of(day, tsla=tsla, macro=one_more) == "primary"


def test_a_flip_session_with_an_uncovered_calendar_was_counted_as_event_free():
    """An uncovered calendar is 'unknown', never 'nothing scheduled'."""
    tsla = [e for e in CAL_EVENTS if e.kind == "deliveries"]          # no earnings entry at all
    assert fs.stratum_of(dt.date(2026, 12, 15), tsla=tsla,
                         macro=list(CAL_MACRO)) == "event_status_unknown"
    assert fs.stratum_of(dt.date(2026, 12, 15), tsla=list(CAL_EVENTS),
                         macro=[]) == "event_status_unknown"


def test_a_stratum_was_pooled_with_the_primary_count(monkeypatch):
    days = sup.trading_days(34)
    odd = {days[3]: "event_morning", days[10]: "r17", days[20]: "early_close"}
    monkeypatch.setattr(fs, "stratum_of", lambda d, **kw: odd.get(d, "primary"))
    nets = [10.0 + (i % 5) for i in range(34)]
    for d in odd:
        nets[days.index(d)] = -500.0
    doc = sup.synthetic_doc(fs, nets)
    s = fs.build_summary(doc)
    primary = s["arms"]["F-FOLLOW"]["primary"]
    assert primary["n"] == 31 and s["sessions_by_stratum"]["primary"] == 31
    assert s["sessions_by_stratum"]["event_morning"] == 1
    assert min(lk["mean_s1_usd"] for lk in primary["looks"]) > 5, "an event night leaked into the mean"
    odd_block = s["arms"]["F-FOLLOW"]["strata"]["event_morning"]
    assert odd_block["n"] == 1 and odd_block["insufficient"] and odd_block["looks"] == []


def test_a_pre_registration_session_was_pooled_with_a_registered_one(monkeypatch):
    monkeypatch.setattr(fs, "stratum_of", lambda d, **kw: "primary")
    doc = sup.synthetic_doc(fs, [10.0, 11.0])
    rec = sup.stored_record(sup.scored(-900.0), sup.scored(-900.0), tier="pre_registration")
    fs.merge_record(doc, dt.date(2026, 10, 1), rec, now=NOW)
    s = fs.build_summary(doc)
    assert s["sessions_registered"] == 2 and s["sessions_pre_registration"] == 1
    assert s["arms"]["F-FOLLOW"]["primary"]["n"] == 2
    day = dt.date(2026, 10, 1)
    _, _, out = sup.standard_session(fs, day=day)
    assert out["tier"] == "pre_registration"
    assert sup.standard_session(fs, day=dt.date(2026, 10, 5))[2]["tier"] == "registered"


# ================================================================ statistics
@pytest.fixture
def primary_only(monkeypatch):
    monkeypatch.setattr(fs, "stratum_of", lambda d, **kw: "primary")


def _noisy(n, centre=20.0):
    return [centre + ((i * 7) % 5) - 2 for i in range(n)]


def _all_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _all_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _all_keys(v)


def test_a_statistic_below_thirty_flips_was_published(primary_only):
    """Under the floor an arm shows its count and nothing else."""
    s = fs.build_summary(sup.synthetic_doc(fs, _noisy(29)))
    block = s["arms"]["F-FOLLOW"]["primary"]
    assert block["n"] == 29 and block["insufficient"] and block["looks"] == []
    assert block["frozen_look"] is None
    banned = {"mean_s1_usd", "sd_s1_usd", "t", "p_two_sided", "interval_s1_usd", "mean_s0_usd",
              "halves_s1_usd", "gate"}
    assert not banned & set(_all_keys(s["arms"]["F-FOLLOW"]))
    assert s["arms"]["F-FOLLOW"]["verdict"]["status"] == "INSUFFICIENT"
    assert s["verdict"]["status"] == "INSUFFICIENT"
    assert fs.exit_code_for(s) == 4
    at_floor = fs.build_summary(sup.synthetic_doc(fs, _noisy(30)))
    assert at_floor["arms"]["F-FOLLOW"]["primary"]["looks"][0]["look"] == 30


def test_the_flip_verdict_was_recomputed_between_registered_looks(primary_only):
    """Between looks the verdict is the look's, frozen: later nights cannot move it."""
    strong, wrecked = _noisy(30), [-400.0] * 15
    at30 = fs.build_summary(sup.synthetic_doc(fs, strong))
    at45 = fs.build_summary(sup.synthetic_doc(fs, strong + wrecked))
    for arm in fs.ARMS:
        a30, a45 = at30["arms"][arm], at45["arms"][arm]
        assert a45["primary"]["n"] == 45 and a30["primary"]["n"] == 30
        assert a45["primary"]["looks"] == a30["primary"]["looks"]
        assert a45["primary"]["frozen_look"] == 30
        assert a45["verdict"] == a30["verdict"]
    at60 = fs.build_summary(sup.synthetic_doc(fs, strong + wrecked + wrecked + wrecked))
    looks = at60["arms"]["F-FOLLOW"]["primary"]["looks"]
    assert [lk["look"] for lk in looks] == [30, 60]
    assert looks[0] == at30["arms"]["F-FOLLOW"]["primary"]["looks"][0]


def test_the_holm_family_left_out_a_registered_arm():
    """Holm runs over both arms; an arm that has not reached the look counts as p = 1."""
    assert fs.holm_adjust({"a": 0.001, "b": 0.04}) == {"a": pytest.approx(0.002), "b": 0.04}
    assert fs.holm_adjust({"a": 0.02, "b": None})["a"] == pytest.approx(0.04)
    assert fs.holm_adjust({"a": 0.03, "b": 0.001}) == {"a": 0.03, "b": pytest.approx(0.002)}
    assert fs.holm_adjust({"a": 0.3, "b": 0.6}) == {"a": pytest.approx(0.6), "b": pytest.approx(0.6)}
    assert fs.holm_adjust({"a": 0.9, "b": 0.0001})["a"] == 0.9


def test_a_flip_gate_that_needed_the_other_arm_passed_on_one_arm_alone(primary_only):
    """One arm at its look, the other not: the family is still two, so the threshold is 0.05 / 2."""
    # mean 1.2, sd 3.05, 30 sessions: t about 2.15, p about 0.04. Significant alone at 0.05, not
    # under Holm over two (the other arm counted at p = 1): 2p is about 0.08. A fixture whose p is
    # near 1e-7 would read 0 == 0 here and could not tell p from 2p.
    nets = [1.2 + (3.0 if i % 2 else -3.0) for i in range(30)]
    other = [None] * 30
    s = fs.build_summary(sup.synthetic_doc(fs, nets, other))
    look = s["arms"]["F-FOLLOW"]["primary"]["looks"][0]
    assert 0.03 < look["p_two_sided"] < 0.05, "the fixture must sit between 0.025 and 0.05"
    assert look["holm_p"] == pytest.approx(2 * look["p_two_sided"], abs=1e-5)
    assert look["holm_p"] > 0.05, "a lone arm cleared the family-wise threshold of 0.05 / 2"
    assert "Holm p < 0.05" in look["gate"]["failed"]
    assert s["arms"]["F-OPP"]["primary"]["n"] == 0


def test_the_flip_gate_was_applied_instead_of_printed(primary_only):
    s = fs.build_summary(sup.synthetic_doc(fs, _noisy(30)))
    assert s["pass_applied"] is False
    arm = s["arms"]["F-FOLLOW"]
    assert arm["verdict"]["status"] == "gate met (printed, never applied)"
    look = arm["primary"]["looks"][0]
    assert look["gate"]["met"] and not look["gate"]["failed"]
    assert fs.exit_code_for(s) == 0
    weak = fs.build_summary(sup.synthetic_doc(fs, [(-1.0) ** i * 10 for i in range(30)]))
    verdict = weak["arms"]["F-FOLLOW"]["verdict"]
    assert verdict["status"] == "no edge shown"
    assert "no edge exists" in verdict["reason"]


def test_a_pass_below_the_projects_bar_was_given(primary_only):
    """The bar is |t| >= 3.3, not the conventional 2: t 2.7 clears everything else and still fails."""
    nets = [9.0 if i % 2 else -3.0 for i in range(30)]
    s = fs.build_summary(sup.synthetic_doc(fs, nets))
    arm = s["arms"]["F-FOLLOW"]
    look = arm["primary"]["looks"][0]
    assert 2.0 < look["t"] < 3.3 and look["holm_p"] < 0.05 and look["interval_s1_usd"][0] > 0
    assert look["gate"]["failed"] == ["t >= +3.3"]
    assert arm["verdict"]["status"] == "no edge shown"


def test_a_pass_with_one_half_negative_was_given(primary_only):
    """The same sign in both halves, by date: a strong first half cannot carry a losing second."""
    nets = [60.0 + (i % 3) for i in range(15)] + [-5.0 - (i % 3) for i in range(15)]
    s = fs.build_summary(sup.synthetic_doc(fs, nets))
    arm = s["arms"]["F-FOLLOW"]
    look = arm["primary"]["looks"][0]
    assert look["t"] >= 3.3 and look["interval_s1_usd"][0] > 0, "the fixture must pass the rest"
    assert look["gate"]["failed"] == ["same sign in both halves"]
    assert arm["verdict"]["status"] == "no edge shown"


def test_a_pass_with_a_negative_plain_price_was_given(primary_only):
    """S0 must also be positive. (A stored S0 below S1 cannot occur in a real run: S1 <= S0.)"""
    doc = sup.synthetic_doc(fs, _noisy(30))
    for rec in doc["sessions"].values():
        rec["grades"]["F-FOLLOW"]["net_s0_usd"] = -1.0
    s = fs.build_summary(doc)
    assert s["arms"]["F-FOLLOW"]["primary"]["looks"][0]["gate"]["failed"] == ["S0 mean also > 0"]
    assert s["arms"]["F-FOLLOW"]["verdict"]["status"] == "no edge shown"


def test_a_significantly_negative_arm_was_called_no_edge(primary_only):
    s = fs.build_summary(sup.synthetic_doc(fs, _noisy(30, centre=-20.0)))
    assert s["arms"]["F-FOLLOW"]["verdict"]["status"] == "significantly negative"


def test_a_pass_resting_on_bars_served_after_the_fact_was_given_a_verdict(primary_only):
    """The two bar tiers are never blended: a pass that needs the after-the-fact ones is withheld."""
    after = fs.build_summary(sup.synthetic_doc(fs, _noisy(30), provenance="as_served_after"))
    assert after["arms"]["F-FOLLOW"]["verdict"]["status"] == "withheld"
    assert after["verdict"]["status"] == "withheld" and fs.exit_code_for(after) == 5
    live = fs.build_summary(sup.synthetic_doc(fs, _noisy(30), provenance="as_seen_live"))
    assert live["arms"]["F-FOLLOW"]["verdict"]["status"] == "gate met (printed, never applied)"
    mixed = sup.synthetic_doc(fs, _noisy(30))
    first = sorted(mixed["sessions"])[0]
    mixed["sessions"][first]["grades"]["F-FOLLOW"]["bars_provenance"] = "as_served_after"
    assert fs.build_summary(mixed)["arms"]["F-FOLLOW"]["verdict"]["status"] == "withheld"


def test_the_flip_view_carried_a_field_a_trading_path_could_act_on(primary_only):
    doc = sup.synthetic_doc(fs, _noisy(31))
    summary = fs.build_summary(doc)
    view = fs.build_view(summary, doc, now=NOW)
    assert view["label"] == "watch-only: never places, sizes or blocks a trade"
    assert view["newest_session"] == max(doc["sessions"])
    assert view["arms"]["F-FOLLOW"]["scored"] == 31 and view["arms"]["F-FOLLOW"]["remaining"] == 0
    bad = [k for k in _all_keys(view) if any(w in k.lower() for w in _FORBIDDEN_FIELD_SUBSTRINGS)]
    assert not bad, f"the view carries {bad}"
    young = fs.build_view(fs.build_summary(sup.synthetic_doc(fs, _noisy(4))),
                          sup.synthetic_doc(fs, _noisy(4)), now=NOW)
    assert young["arms"]["F-FOLLOW"]["remaining"] == 26


# ================================================================ the stored file
def test_a_written_flip_decision_was_rewritten_after_the_outcome_was_known():
    """A stored record is never replaced: a disagreeing recomputation goes to the audit trail."""
    doc = fs.new_document(NOW)
    _, _, first = sup.standard_session(fs)
    assert fs.merge_record(doc, DAY, first, now=NOW) == "added"
    stored = json.loads(json.dumps(doc["sessions"][DAY.isoformat()]))
    snaps = [dataclasses.replace(s, quotes={**s.quotes}) for s in sup.standard_snaps()]
    for s in snaps:
        if s.ingest.astimezone(ET).strftime("%H:%M") == "10:06":
            s.quotes[sup.CALL] = sup.Q(2.40, 2.44)               # a better exit, found afterwards
    second = sup.evaluate(fs, sup.World(snaps), sup.bar_records(sup.standard_path(), day=DAY))
    later = NOW + dt.timedelta(hours=1)
    assert fs.merge_record(doc, DAY, second, now=later) == "mismatch"
    now_stored = doc["sessions"][DAY.isoformat()]
    audit = now_stored["audit"]
    assert {k: v for k, v in now_stored.items() if k != "audit"} == {
        k: v for k, v in stored.items() if k != "audit"}, "the stored record was replaced"
    assert len(audit) == 1 and audit[0]["kind"] == "recomputation_mismatch"
    assert any("net_s0_usd" in p for p in audit[0]["differs"])


def test_a_rerun_duplicated_a_flip_session():
    doc = fs.new_document(NOW)
    _, _, out = sup.standard_session(fs)
    assert fs.merge_record(doc, DAY, out, now=NOW) == "added"
    again = sup.standard_session(fs, now=NOW + dt.timedelta(days=3))[2]
    assert again["decision"]["written_at"] != out["decision"]["written_at"]
    assert fs.merge_record(doc, DAY, again, now=NOW + dt.timedelta(days=3)) == "unchanged"
    assert len(doc["sessions"]) == 1 and doc["sessions"][DAY.isoformat()]["audit"] == []
    assert doc["sessions"][DAY.isoformat()]["decision"]["written_at"] == out["decision"]["written_at"]


# ================================================================== isolation
def test_the_flip_replay_ran_in_session():
    """The nightly runner may only call this after 16:05 ET; the guard lives in the script, and the
    module refuses to write a naive 'now' for any hour."""
    with pytest.raises(ValueError, match="naive"):
        fs.new_document(dt.datetime(2026, 10, 6, 10, 0))
    assert fs.new_document(NOW)["created_at"].endswith("+00:00")


def test_nothing_in_the_bot_imports_the_flip_shadow():
    """A shadow tool is off the trading path: only scripts and tests may import it."""
    offenders = []
    for path in (ROOT / "src").rglob("*.py"):
        if path == MODULE:
            continue
        if "flip_shadow" in path.read_text():
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"the trading path reaches the shadow: {offenders}"


def test_the_bot_loaded_the_flip_shadow_at_import():
    """Requirement zero: with the shadow merged, the bot's own entry point is unchanged. Importing the
    application loads none of the shadow, so the trading loop is identical with or without it."""
    code = (f"import sys\nsys.path.insert(0, {str(ROOT / 'src')!r})\n"
            "import tbot.app\n"
            "print('\\n'.join(sorted(m for m in sys.modules if 'flip_shadow' in m)))\n")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         check=True, timeout=300)
    assert run.stdout.split() == [], run.stdout


ALLOWED_IMPORTS = {
    "tbot.broker.fees", "tbot.compute.timeto", "tbot.data", "tbot.learning.evidence",
    "tbot.market_calendar", "tbot.research", "tbot.shadow_learning.research", "tbot.research.readiness",
}


def test_the_flip_module_imported_a_trading_module():
    """Static: every tbot import is on a short allow-list of pure modules."""
    tree = ast.parse(MODULE.read_text())
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("tbot"):
            mods.add(node.module)
        elif isinstance(node, ast.Import):
            mods.update(a.name for a in node.names if a.name.startswith("tbot"))
    assert mods <= ALLOWED_IMPORTS, sorted(mods - ALLOWED_IMPORTS)
    banned = ("tbot.engine", "tbot.app", "tbot.llm", "tbot.agents", "tbot.learning.shadow",
              "tbot.risk", "tbot.paper_trading.risk", "tbot.money", "tbot.web", "tbot.paper_trading.web")
    assert not [m for m in mods if m.startswith(banned)]


def test_the_flip_module_loaded_a_trading_module_or_a_model_at_runtime():
    code = (f"import sys\nsys.path.insert(0, {str(ROOT / 'src')!r})\n"
            "import tbot.shadow_learning.research.flip_shadow\n"
            "print('\\n'.join(sorted(sys.modules)))\n")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         check=True, timeout=180)
    loaded = set(run.stdout.split())
    brokers = {m for m in loaded if m.startswith("tbot.broker")}
    assert brokers <= {"tbot.broker", "tbot.broker.base", "tbot.broker.fees"}, sorted(brokers)
    for mod in ("tbot.app", "tbot.engine", "tbot.llm", "tbot.agents", "tbot.learning.shadow",
                "tbot.web", "tbot.paper_trading.web"):
        assert not [m for m in loaded if m == mod or m.startswith(mod + ".")], mod
    sdk = sorted(m for m in loaded if m.split(".")[0] in ("webull", "alpaca", "ib_insync"))
    assert not sdk, f"a brokerage SDK is loaded by the module: {sdk}"


def test_the_flip_module_performed_io():
    """The module is pure: no file, socket, subprocess or database in its source."""
    tree = ast.parse(MODULE.read_text())
    called = {n.func.id for n in ast.walk(tree)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert "open" not in called and "print" not in called
    assert not names & {"socket", "sqlite3", "subprocess", "requests", "httpx", "urllib"}
    assert not attrs & {"read_text", "write_text", "read_bytes", "write_bytes", "connect",
                        "urlopen", "environ", "getenv"}
