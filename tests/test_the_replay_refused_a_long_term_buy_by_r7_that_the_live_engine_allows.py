"""R7 in the rule loop's session replay (REPLAY-R7, 24 Nov 2026): a ``long_term`` buy that the live engine does not
hold to R7 must not be held to it in the replay.

The mistake it guards: the live engine builds its ``RuleContext`` with ``r7_enforced`` False for a real-tier ``long_term`` BUY
on a paper profile whose ``paper_friction_budget_enabled`` switch is off (PAPER-LOSS-HALTS-OFF, 18 Nov 2026). The rule loop's
replay built its own context and left the field at its default True, so R7, the day's friction budget, refused replayed
``long_term`` buys that the live bot makes. The control (``long_term@base``, "a copy of the live strategy") and every arm were
then judged under a rule the bot does not run. At the live float of $2,000 the control opened 31 lots with R7 and 55 without it
over the eight entry sessions of the research brief; at the nightly's default float of $5,000 the effect is small. The brief is
``docs/audit/research/rule-loop-replay-r7-long-term-2026-11-24.md`` (local only).

The fix is one predicate in the replay, read ONLY from the rule's own frozen config (never the host's), that copies the engine's
predicate and its tier half, and fails closed: an absent or inexact key keeps R7. No ``DEFAULTS`` key is added (a new key moves
every freeze), and no registered rule's hash moves. Every test is named after the mistake it guards. The end-to-end tests run one
synthetic session through ``replay.replay_session``; the differential test runs the live ``Engine._rule_context``.
"""
from __future__ import annotations

import ast
import datetime as dt
import inspect
import itertools
import json
import re
from pathlib import Path

import pytest

from tbot.config import DEFAULTS, load_config
from tbot.engine import Engine
from tbot.learning.paper_loss_halts_boot import report_paper_loss_switches
from tbot.learning.tier_promotion import tier_from_mode
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.shadow_learning.rules import intake, interpret
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules.frozen import FrozenConfig
from tbot.shadow_learning.rules.research import replay
from tests._rule_loop_support import real_dead_families
from tests._rule_replay_support import make_frozen, make_rule, rising_open
from tests.test_halts_book_exits import engine_for, snapshot_of
from tests.test_risk_rules import quote
from tests.test_rule_replay_bases import _day
from tests.test_rule_replay_one_side import _envelope_frozen, _same_day
from tests.test_rule_replay_session import D2, EVERY, FLOAT, World, _plan

ROOT = Path(__file__).resolve().parent.parent
R7 = "paper_friction_budget_enabled"
OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)

OFF_ON_PAPER = {R7: False, "profile": "paper", "long_term_mode": "act"}
"""What the live paper bot runs and what the eight registered rules of 19 Nov carry: the switch off, paper, mode act."""
TIGHT = {"daily_friction_budget_fraction": 0.0001}
"""A $0.50 budget on a $5,000 float, against a round trip of dollars: R7 refuses every buy it judges."""


def _freeze(**over) -> FrozenConfig:
    return _envelope_frozen(**{**OFF_ON_PAPER, **TIGHT, **over})


def _buy(strategy: str | None = "long_term", sides=(Side.BUY,), meta="default") -> OrderIntent:
    q = quote(bid=1.39, ask=1.41, last=1.40)
    if meta == "default":
        meta = {} if strategy is None else {"strategy": strategy}
    return OrderIntent(legs=[Leg(quote=q, side=side) for side in sides], quantity=1, limit_price=1.42,
                       submitted_at=OPEN, quote_age_s=60.0, underlying_age_s=5.0, meta=meta)


def _off(intent: OrderIntent, config: dict) -> bool:
    return replay._r7_is_off_for(intent, config)


# ------------------------------------------------------------------------- the mistake, end to end
def test_the_replay_refused_a_long_term_buy_by_r7_that_the_live_engine_allows(tmp_path):
    """Paper, the switch off, mode act, a budget a single round trip exceeds: the live engine buys (R7 'not enforced on
    paper'), so the replayed rule buys too, and R7 is in no refusal."""
    rs = _same_day(tmp_path, _freeze())
    assert rs.judged
    assert rs.lots_opened, f"the replay refused the buy (refusals {dict(rs.refusals)})"
    assert not rs.refusals.get("R7"), dict(rs.refusals)


def test_the_replay_judged_r7_off_for_a_rule_whose_freeze_said_it_was_on(tmp_path):
    """The control of the test above: the same session and the same budget with the freeze's switch True. R7 judges and
    refuses every buy, as it always did."""
    rs = _same_day(tmp_path, _freeze(**{R7: True}))
    assert rs.lots_opened == [], _rights(rs)
    assert rs.refusals.get("R7", 0) > 0, dict(rs.refusals)


def _rights(rs) -> list[str]:
    return [lot["right"] for lot in rs.lots_opened]


def test_the_replay_read_the_r7_switch_from_the_host_and_not_from_the_rules_own_freeze(tmp_path, monkeypatch):
    """Two rules with opposite freezes, replayed while the HOST says the opposite of each: every rule follows its own freeze.
    A replay that read the live ``DEFAULTS`` or the environment would give both rules the host's answer."""
    off_rule, on_rule = _freeze(), _freeze(**{R7: True})
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    monkeypatch.setitem(DEFAULTS, R7, True)
    monkeypatch.setenv("TBOT_PAPER_FRICTION_BUDGET_ENABLED", "true")
    freeze_says_off = _same_day(tmp_path / "a", off_rule)
    monkeypatch.setitem(DEFAULTS, R7, False)
    monkeypatch.setenv("TBOT_PAPER_FRICTION_BUDGET_ENABLED", "false")
    freeze_says_on = _same_day(tmp_path / "b", on_rule)
    assert freeze_says_off.lots_opened and not freeze_says_off.refusals.get("R7"), (
        "the replay followed the host's switch (True) and not its own freeze (False)")
    assert freeze_says_on.lots_opened == [] and freeze_says_on.refusals.get("R7", 0) > 0, (
        "the replay followed the host's switch (False) and not its own freeze (True)")


def test_a_freeze_with_no_r7_switch_turned_the_budget_off(tmp_path):
    """A freeze that does not say (an old or hand-made one) is not 'off': R7 stays, the fail-closed side."""
    frozen = _envelope_frozen(drop=R7, **{**OFF_ON_PAPER, **TIGHT})
    assert R7 not in frozen
    rs = _same_day(tmp_path, frozen)
    assert rs.lots_opened == [] and rs.refusals.get("R7", 0) > 0, (_rights(rs), dict(rs.refusals))


def test_a_shadow_tier_long_term_rule_lost_r7_in_the_replay(tmp_path):
    """The tier half of the engine's rule: R7 is exempted only for a REAL-tier ``long_term`` buy. A rule whose freeze says
    ``long_term_mode`` shadow keeps R7, end to end."""
    rs = _same_day(tmp_path, _freeze(long_term_mode="shadow"))
    assert rs.lots_opened == [] and rs.refusals.get("R7", 0) > 0, (_rights(rs), dict(rs.refusals))


@pytest.mark.parametrize("mode", ["shadow", "ACT", " act", "act ", "", None, 1, True, "paper"])
def test_an_unreadable_long_term_mode_exempted_a_buy_from_r7(mode):
    """Only the exact string ``act`` is the paper tier (``tier_from_mode``); anything else keeps R7."""
    config = {**OFF_ON_PAPER, "long_term_mode": mode}
    assert _off(_buy(), config) is False, repr(mode)
    assert tier_from_mode(mode) == "shadow"
    assert _off(_buy(), {**OFF_ON_PAPER}) is True, "the control: the exact string act is exempted"


def test_a_missing_long_term_mode_exempted_a_buy_from_r7():
    config = {k: v for k, v in OFF_ON_PAPER.items() if k != "long_term_mode"}
    assert _off(_buy(), config) is False


@pytest.mark.parametrize("profile", ["prod", "Paper", "PAPER", " paper", None, "", 1])
def test_a_prod_profile_freeze_lost_r7_in_the_replay(profile):
    """``build_frozen`` refuses a prod freeze; a file made by hand can still say anything. Only the exact profile ``paper``
    is paper (``paper_r7_off``): every other value keeps R7."""
    assert _off(_buy(), {**OFF_ON_PAPER, "profile": profile}) is False, repr(profile)


def test_a_missing_profile_exempted_a_buy_from_r7():
    config = {k: v for k, v in OFF_ON_PAPER.items() if k != "profile"}
    assert _off(_buy(), config) is False


@pytest.mark.parametrize("switch", [True, 0, 1, None, "false", "False", "off", ""])
def test_a_switch_that_was_not_the_boolean_false_exempted_a_buy_from_r7(switch):
    """``paper_r7_off`` judges the switch with ``is False``: a 0, an empty string, a string or None is not off."""
    assert _off(_buy(), {**OFF_ON_PAPER, R7: switch}) is False, repr(switch)


def test_a_missing_switch_exempted_a_buy_from_r7():
    config = {k: v for k, v in OFF_ON_PAPER.items() if k != R7}
    assert _off(_buy(), config) is False


def test_a_sell_leg_or_a_mixed_order_was_exempted_from_r7():
    """The predicate needs a BUY: a sell leg, a mixed order or no legs keeps R7 (the live ``_r7_off_candidate``)."""
    assert _off(_buy(), OFF_ON_PAPER) is True
    assert _off(_buy(sides=(Side.SELL,)), OFF_ON_PAPER) is False
    assert _off(_buy(sides=(Side.BUY, Side.SELL)), OFF_ON_PAPER) is False
    assert _off(_buy(sides=()), OFF_ON_PAPER) is False


def test_a_missing_meta_was_exempted_from_r7():
    """``meta`` None or a tag that is not exactly ``long_term`` keeps R7, as the engine does."""
    assert _off(_buy(meta=None), OFF_ON_PAPER) is False
    assert _off(_buy(meta={}), OFF_ON_PAPER) is False
    assert _off(_buy(strategy="long_term_x"), OFF_ON_PAPER) is False
    assert _off(_buy(strategy="LONG_TERM"), OFF_ON_PAPER) is False


# ----------------------------------------------------------------------------- the other bases
def test_another_base_lost_r7_in_the_replay(tmp_path):
    """The plan's own order tag (the one the replay hands the risk engine) is exempted for ``long_term`` and for no other
    base: a drive, MACD/RSI or desk rule keeps R7, as live (a shadow tier or a promoted strategy keeps it)."""
    frozen = make_frozen(**OFF_ON_PAPER)
    seen = {}
    for seed, base in (("long_term@base", "long_term"), ("opening_drive@base", "opening_drive"),
                       ("macd_rsi@base", "macd_rsi"), ("signal_desk_momentum@base", "signal_desk")):
        plan = interpret.plan_for(make_rule(seed, frozen), float_dollars=FLOAT)
        assert plan.base.startswith(base), (seed, plan.base)
        seen[seed] = _off(_buy(strategy=None, meta=plan.order_tag), dict(plan.plain))
    assert seen == {"long_term@base": True, "opening_drive@base": False, "macd_rsi@base": False,
                    "signal_desk_momentum@base": False}, seen


def test_the_opening_drive_replay_lost_r7_when_the_freeze_said_off(tmp_path):
    """End to end: an opening-drive rule under the same freeze (switch off, paper, a $0.50 budget) buys nothing, because the
    live drive keeps R7 (a promoted drive is judged by R7). The control with the ordinary budget buys."""
    world = World(tmp_path)
    _day(world, rising_open())
    world.book(D2, EVERY)
    world.write()
    tight = _plan("opening_drive@base", make_frozen(opening_drive_end_min=28.0, **OFF_ON_PAPER, **TIGHT))
    rs = replay.replay_session(world.freeze(D2), [tight], replay.CarryState()).rules[replay.rule_key(tight)]
    assert rs.lots_opened == [] and rs.refusals.get("R7", 0) > 0, dict(rs.refusals)
    ordinary = _plan("opening_drive@base", make_frozen(opening_drive_end_min=28.0, **OFF_ON_PAPER))
    bought = replay.replay_session(world.freeze(D2), [ordinary], replay.CarryState()).rules[replay.rule_key(ordinary)]
    assert bought.lots_opened, "the fixture is wrong: the ordinary drive rule buys nothing here"


# ------------------------------------------------------------------- the differential, against the engine
def _engine_context(eng: Engine, config: dict, intent: OrderIntent):
    eng.config = config
    return eng._rule_context(OPEN, {}, None, term=(None, None, None), intent=intent)


def _meta_cases():
    return {"long_term": {"strategy": "long_term"}, "opening_drive": {"strategy": "opening_drive"},
            "signal_desk_mean_reversion": {"strategy": "signal_desk_mean_reversion"}, "no tag": {}, "meta None": None}


def test_the_replay_and_the_live_engine_disagreed_about_which_buys_keep_r7():
    """The replay's predicate against ``Engine._rule_context(...).r7_enforced`` for every cell of a grid: the profile, the
    switch, the mode, the strategy tag, the legs. The two copies of one predicate cannot drift."""
    eng = engine_for(Portfolio(starting_cash=2000.0), snapshot_of(quote(bid=1.39, ask=1.41, last=1.40), at=OPEN), now=OPEN)
    base = {**load_config(env={})}
    profiles = ["paper", "prod", "Paper", None, "absent"]
    switches = [False, True, 0, None, "false", "absent"]
    modes = ["act", "shadow", "ACT", None, "absent"]
    sides = {"buy": (Side.BUY,), "sell": (Side.SELL,), "buy+sell": (Side.BUY, Side.SELL), "none": ()}
    metas = _meta_cases()
    exempted = checked = 0
    for profile, switch, mode in itertools.product(profiles, switches, modes):
        config = dict(base)
        for key, value in (("profile", profile), (R7, switch), ("long_term_mode", mode)):
            if value == "absent":
                config.pop(key, None)
            else:
                config[key] = value
        for (meta_name, meta), (side_name, legs) in itertools.product(metas.items(), sides.items()):
            intent = _buy(meta=meta, sides=legs)
            live = _engine_context(eng, config, intent).r7_enforced
            assert (not _off(intent, config)) is live, (profile, switch, mode, meta_name, side_name, live)
            exempted += not live
            checked += 1
    assert checked == len(profiles) * len(switches) * len(modes) * len(metas) * len(sides)
    assert exempted == 1, f"the grid should exempt exactly one cell (paper, False, act, long_term, buy): {exempted}"
    for mode in ("act", "shadow", "ACT", None):
        assert (replay._r7_is_off_for(_buy(), {**OFF_ON_PAPER, "long_term_mode": mode})
                is (tier_from_mode(mode) == "paper")), mode


# ------------------------------------------------------------------------ no key, no hash, no new producer
GOLDEN_RULE_HASHES = {
    "seed/long_term@base": "f9548a238ca710f3d0591f3a9151ef47e1ad9f54a222f7dcfb825f2b51a80e62",
    "seed/long_term@dte21": "c528323ddff52eea2064c16e4249bb546aadb2d40f3f1526fef074a819bcd8eb",
    "seed/long_term@floor_ride": "675aefa54733edd61134c6e910a85ac419c51b8cd7034159343fda3dd345a3d5",
    "seed/long_term@one_a_day": "836a8e1893766b4b1039f9494a67b524273a24a1169562e3c8ef23387fb0a298",
    "seed/long_term@one_lot": "d714856f604092517d836c5b02ced6b2344f3a9de27ac8a9517d1d70dce185b6",
    "seed/long_term@overnight": "54e0a04a3478aee4c6a78a4f00100ee897f55e7547585cbbf5ded785ed64c0ea",
    "seed/long_term@stop20": "34300492bce89ef801b1140af17642aea2f4026993f81efb305c8563eb9a31c6",
    "seed/long_term@stop25": "16df59db2d95169a861bc6b49f26994b0c5eb459fcd4daa337a13beab834e935",
    "seed/long_term@target20": "65bef82b889428cf36f06c3b657b990b030c7aee319153e651d2f49ae77217ef",
    "seed/long_term@trendhold": "d52696d8078027d558c7c9d4c2e1d57a186a6df12f797af9c808cd8c70a25bfe",
    "seed/macd_rsi@base": "065b4fb54a0148aa4366b1b90f7868637635d374e08f9317e5140e61e8ac9efb",
    "seed/macd_rsi@trendhold": "c07c633c770fe8d03b54e93ac127dfa9c2021ea7c93c49ebd590298b6b976c34",
    "seed/opening_drive@adx20": "1d32d24d546c4b927bc4b4aa37feea2314edf90a29d4c302db680c0780fc8893",
    "seed/opening_drive@base": "e0eb1effb02a399fcae52a6d35096ce9649a6d77e9ad8f4425670062090db4b3",
    "seed/opening_drive@trendhold": "bc6ce2b83b04b8587c748a11c6f77be3a3941e1e98aff3576bac33656e3a92f3",
    "seed/signal_desk_macd_cross@base": "756d1db641429f86399923cf14a898d2786b3b8dda1c62372bbe8cfe91fecb59",
    "seed/signal_desk_macd_cross@trendhold": "cb6f561e69679911fdab20d5cbfb508d4a45d8b2bea6aa1493b27aec6698c219",
    "seed/signal_desk_macd_cross_inverted@base": "c11a027c0b61d1bcaaf733a5dc64989064152cafebb6fb1426723661b1ca704f",
    "seed/signal_desk_mean_reversion@base": "8cbb79d019af694e5a7ee67a9875f20bf2cc075ff35b080fe6377a11e8f1e6dc",
    "seed/signal_desk_mean_reversion@trendhold": "9cbd63f14d074fbbd31f0179864df6f4db4cee2b38ba8c9ed62850905609f848",
    "seed/signal_desk_mean_reversion_inverted@base": "0f8c6556b244c6da255fa593a002df2182dd5989ddb96f200afd261b84415a56",
    "seed/signal_desk_momentum@base": "3f4978eb3ad4f001467c41d917e864418cd5f72eca89075a6936ab47edd7a0a8",
    "seed/signal_desk_momentum@trendhold": "62bdb8cd8ee3100ba6e02bf4e8b64b9866d8ffc5d4c48dbd5597743d0ceb01e6",
    "seed/signal_desk_momentum_inverted@base": "9529c60f9001027f99fd3c2425a166b04a6e36409b2b0ef0c32bfd4be7b4fc79",
    "versions/opening_drive@inverse": "bf4dd363285f3b824ff3e77d5f88a9788192adf0109f8728e11b07204df9742f",
}
"""The registered rule hash of each seed and version file under the sealed freeze fixture of 22 Nov
(``tests/fixtures/od_arms_freeze_2026_11_22.json``, the stop row of 15% on top), computed on ``20529576`` before this fix.
Re-pinned on 26 Nov 2026 (LONG-TERM-STOP-10): the ten ``long_term@`` seeds are held under the same fixture with the stop row of 10% on top (the
live stop from his answer of 26 Nov, 20:40:38 ET: the control is refused under a freeze that says 15%), so their ten hashes moved with their
edit and with the freeze. The other fifteen files are held under the 15% row exactly as before and did not move."""


def test_a_replay_r7_change_moved_a_registered_rules_hash_or_the_freeze():
    """No seed's or version file's registered hash under the SEALED freeze fixture moved: the fix is in the replay, which no hash covers.
    The check is per file (``all(seen[k] == v for k, v in GOLDEN_RULE_HASHES.items())``), not an exact set: a seed or a ``DEFAULTS`` key added
    ELSEWHERE (a build that joins later) must not turn this red, and it does not, because the freeze is the fixture's own values and the hash
    covers the rule body and that freeze only. What it guards: an edit of a sealed rule file, or of the freeze fixture, in this build."""
    assert len(GOLDEN_RULE_HASHES) == 25
    record = json.loads((ROOT / "tests" / "fixtures" / "od_arms_freeze_2026_11_22.json").read_text(encoding="utf-8"))
    record["values"]["long_term_stop_fraction"] = 0.15
    frozen = FrozenConfig.from_record(record)
    record_stop10 = {**record, "values": {**record["values"], "long_term_stop_fraction": 0.10}}
    frozen_stop10 = FrozenConfig.from_record(record_stop10)                 # the ten long_term@ seeds: the live stop is 10%
    for key in ("profile", R7, "long_term_mode"):
        assert key in frozen.hashed_part()["values"], f"the freeze does not hold {key}"
    seen = {}
    for folder in ("seed", "versions"):
        for path in sorted((ROOT / "rules" / folder).glob("*.json")):
            freeze = frozen_stop10 if path.stem.startswith("long_term@") else frozen
            out = sc.validate_rule(intake.read_rule_file(path), frozen=freeze, dead_families=real_dead_families())
            seen[f"{folder}/{path.stem}"] = out.rule_hash if isinstance(out, sc.Rule) else "REFUSED"
    moved = {k: (v, seen.get(k)) for k, v in GOLDEN_RULE_HASHES.items() if seen.get(k) != v}
    assert not moved, f"a sealed rule file's registered hash moved (expected, seen): {moved}"
    assert all(seen[k] == v for k, v in GOLDEN_RULE_HASHES.items())


class _SpyConfig(dict):
    """A config that records every key asked of it."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.read: set = set()

    def get(self, key, default=None):
        self.read.add(key)
        return super().get(key, default)

    def __getitem__(self, key):
        self.read.add(key)
        return super().__getitem__(key)

    def __contains__(self, key):
        self.read.add(key)
        return super().__contains__(key)


def test_the_replay_predicate_read_a_default_that_a_freeze_may_not_hold():
    """The predicate reads exactly the three keys every freeze already holds (``profile``, ``paper_friction_budget_enabled``,
    ``long_term_mode``) and no other, so it needs no ``DEFAULTS`` key and a key added elsewhere cannot move it. Read through a config
    that records what it was asked, for the exempt case (all three) and for every case that stops early (a subset)."""
    three = {R7, "profile", "long_term_mode"}
    exempt = _SpyConfig(OFF_ON_PAPER)
    assert _off(_buy(), exempt) is True
    assert exempt.read == three, exempt.read
    for config, intent in ((dict(OFF_ON_PAPER, profile="prod"), _buy()), (dict(OFF_ON_PAPER, **{R7: True}), _buy()),
                           (dict(OFF_ON_PAPER, long_term_mode="shadow"), _buy()), (dict(OFF_ON_PAPER), _buy(strategy=None)),
                           (dict(OFF_ON_PAPER), _buy(sides=(Side.SELL,)))):
        spy = _SpyConfig(config)
        _off(intent, spy)
        assert spy.read <= three, spy.read
    source = inspect.getsource(replay._r7_is_off_for)
    assert "DEFAULTS" not in source and "long_term_enabled" not in source


def test_the_replay_gate_table_said_r7_was_applied_when_the_engine_does_not():
    """The gate table says what the replay does. It said 'R1-R22 risk engine: replayed' and nothing about R7, while the
    engine skips R7 for this buy. The common row keeps its name (a test reads it); a row of its own says R7."""
    table = {g.gate: g for g in interpret.GATE_TABLES["long_term"]}
    row = table["R7 friction budget"]
    assert row.status == "replayed"
    for words in (R7, "long_term_mode", "profile", "not enforced", "PAPER-LOSS-HALTS-OFF", "enforced in every other case"):
        assert words in row.note, (words, row.note)
    # 27 Nov 2026 (LONG-TERM-FIRST-ENTRY): the common row names R23 as well, so it reads R1-R23.
    assert "R1-R23 risk engine" in table
    for base in ("opening_drive", "macd_rsi"):
        assert "R7 friction budget" not in {g.gate for g in interpret.GATE_TABLES[base]}, base


def test_the_gate_table_said_nothing_of_four_live_long_term_rules_the_replay_lacks():
    """Four things the live strategy has and the replay does not: the profit floor, its pause, the entry read with its one
    re-send, and the 10-minute last-entry buffer. They were in the seed text and the pre-registration, and not in the gate table."""
    table = {g.gate: g for g in interpret.GATE_TABLES["long_term"]}
    for name in ("profit floor and its pause", "entry read and re-send", "last-entry buffer, 10 minutes"):
        assert table[name].status == "dropped", name
        assert table[name].note, name
    assert "for a same-day rule" in table["last-entry buffer, 10 minutes"].note, (
        "the replay stops entries with the whole-tick gate only for a same-day rule (replay.py: `if not plan.exit.overnight`)")


def test_a_long_term_result_carried_no_label_for_what_the_replay_does_not_do():
    """``Plan.not_as_live`` reaches ``session_result.labels_json`` and the CLI. It was empty for a ``long_term`` plan, so a
    result row of the control said nothing about the floor, the entry read or the last-entry buffer. One line, for ``long_term``
    plans only: the drive, MACD/RSI and the desk do not carry it (a review mutant put it on the drive's plans and survived)."""
    lt = interpret.plan_for(make_rule("long_term@base", make_frozen()), float_dollars=FLOAT)
    text = " | ".join(lt.not_as_live)
    assert lt.not_as_live and lt.not_as_live[0].startswith("long_term: not as live"), lt.not_as_live
    for words in ("profit floor", "entry read", "re-send", "last-entry buffer"):
        assert words in text, (words, text)
    for seed in ("opening_drive@base", "macd_rsi@base", "signal_desk_momentum@base"):
        other = interpret.plan_for(make_rule(seed, make_frozen()), float_dollars=FLOAT)
        assert not any(line.startswith("long_term:") for line in other.not_as_live), seed


def test_a_long_term_result_said_nothing_of_the_virtual_float():
    """The replay's virtual float is the run's, not the live one: the nightly's default is $5,000 and the live float was $2,000 on
    24 Nov 2026. R14 (buying power) and R15 (exposure) are judged against the float. R21 is NOT: it compares the open ``long_term`` cost
    with the fixed ``long_term_capital_dollars`` ($2,000), so a label that said R21 binds on the float was wrong (verifier note 4). At
    $2,000 on 20 Nov each of the three refused about 270 cycles once R7 was off, so a result at another float is not comparable. The
    label says the float of THIS run and the two others, for ``long_term`` plans only."""
    assert replay.ReplayParams().float_dollars == 5000.0, "the label says the nightly's default is $5,000: read it again"
    rule = make_rule("long_term@base", make_frozen())
    at_2000 = " | ".join(interpret.plan_for(rule, float_dollars=2000.0).not_as_live)
    at_5000 = " | ".join(interpret.plan_for(rule, float_dollars=5000.0).not_as_live)
    for words in ("virtual float $2,000", "default is $5,000", "live float was $2,000", "R14 and R15 are judged against the float",
                  "R21 against the fixed long_term_capital_dollars", "not comparable"):
        assert words in at_2000, (words, at_2000)
    assert "R14, R15 and R21" not in at_2000 and "R21 bind" not in at_2000, "R21 does not bind on the float"
    assert "virtual float $5,000" in at_5000 and "virtual float $2,000" not in at_5000, at_5000
    other = interpret.plan_for(make_rule("macd_rsi@base", make_frozen()), float_dollars=2000.0)
    assert not any("virtual float" in line for line in other.not_as_live)


def test_the_replay_set_r7_enforced_somewhere_other_than_the_one_derived_call():
    """In ``replay.py`` the keyword ``r7_enforced`` appears exactly once, with a value built from ``_r7_is_off_for``, and the
    one call that builds the context passes the rule's own config to it. Another producer of the field would be a second
    decision about R7."""
    tree = ast.parse(inspect.getsource(replay))
    keywords = [n for n in ast.walk(tree) if isinstance(n, ast.keyword) and n.arg == "r7_enforced"]
    assert len(keywords) == 1, keywords
    value = keywords[0].value
    assert isinstance(value, ast.UnaryOp) and isinstance(value.op, ast.Not), ast.dump(value)
    call = value.operand
    assert isinstance(call, ast.Call) and getattr(call.func, "id", None) == "_r7_is_off_for", ast.dump(value)
    assert len(call.args) == 2
    names = {n.id for n in ast.walk(call) if isinstance(n, ast.Name)}
    assert names <= {"_r7_is_off_for", "intent", "config"}, names
    assert "run.cfg.rule_config()" in inspect.getsource(replay), "the config is the rule's own, from run.cfg.rule_config()"


def test_the_replay_read_the_hosts_config_for_r7():
    """The predicate takes the rule's config as an argument and names neither the host's loader nor ``DEFAULTS``."""
    source = inspect.getsource(replay._r7_is_off_for)
    for name in ("load_config", "DEFAULTS", "os.environ", "environ"):
        assert name not in source, name
    first = inspect.getsource(replay)
    assert "from tbot.config import paper_r7_off" in first or "import paper_r7_off" in first


# ------------------------------------------------------------------------ the texts that said the replay keeps R7
def test_the_boot_line_said_the_replays_keep_r7(real_paper_loss_switches):
    """The boot line of ``paper_loss_halts_boot`` (a bot-loaded text, shown after the next restart) said "the Strategy Lab
    and the replays keep R7". The nightly rule loop's replay no longer does for a ``long_term`` rule, and the line says how it
    differs from the engine (a review note: "follows each rule's own frozen config, as the engine does" was vague, because the
    engine follows the LIVE config). The pinned words ("keep R7") stay for the Lab and the older exit replay."""
    config = load_config(env={})
    _halts, budget = report_paper_loss_switches(config, dict(config), {}, {})
    assert "the Strategy Lab and the replays keep R7" not in budget, budget
    assert "the Strategy Lab and the older exit replay keep R7" in budget, budget
    assert "nightly rule loop" in budget and "frozen config" in budget, budget
    assert "only for a long_term rule" in budget and "the live engine follows the live config" in budget, budget
    assert "as the engine does" not in budget, budget


def test_the_config_comment_said_the_replays_keep_r7():
    """The comment beside the two switches in ``config.py`` said "the Lab and the replays keep R7 (... set only by
    ``Engine._rule_context``)", and so did the comment on ``RuleContext.r7_enforced`` in ``risk/rules.py`` ("ONLY
    ``Engine._rule_context`` ever sets it": a review finding, S1). Both name the second producer now. CLAUDE.md's sentence of
    18 Nov stays as the record and a dated amendment follows it (``tests/test_evening_18_nov_claude_md_entries.py`` pins the old sentence)."""
    cfg = re.sub(r"[\s#]+", " ", (ROOT / "src" / "tbot" / "config.py").read_text(encoding="utf-8"))
    assert "Strategy Lab and the replays keep R7" not in cfg
    assert "Strategy Lab and the older exit replay keep R7" in cfg
    assert "replay._r7_is_off_for" in cfg and "REPLAY-R7" in cfg
    rules = re.sub(r"[\s#]+", " ", (ROOT / "src" / "tbot" / "risk" / "rules.py").read_text(encoding="utf-8"))
    assert "and ONLY `Engine._rule_context` ever sets it" not in rules
    assert "the Strategy Lab, the replays and every hand-built context keep the default" not in rules
    for words in ("REPLAY-R7", "`replay._r7_is_off_for`", "the nightly rule loop's replay", "from the rule's own frozen config",
                  "Strategy Lab, the older exit replay and every hand-built context keep the default True"):
        assert words in rules, words


def test_the_pre_registration_note_said_nothing_of_r7_in_the_replay():
    """The arms note is PREPARED, NOT PINNED: one sentence says the replay applies R7 as the live engine does."""
    text = re.sub(r"\s+", " ", (ROOT / "docs" / "research" / "long-term-arms-preregistration-2026-11-24.md").read_text(encoding="utf-8"))
    assert "R7 is not enforced for `long_term` in the replay, as live" in text
    assert "the 10-minute last-entry buffer" in text
